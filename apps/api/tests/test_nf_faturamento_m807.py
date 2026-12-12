"""M-807 (11/12/2026): Faturador › Faturamento NF com a barra da Pedidos.

A rota GET /api/nf-cadastro/faturamento ganha o período (De/Até, dias de Brasília) pelo dia da
compra ou do envio (`por`) e, na linha, o SKU, o Produto e o Valor do próprio pedido e o dia do
envio. Só leitura. Confere:
- sem `por`: a linha de antes, com as mesmas chaves (os campos novos nem saem) e a janela de `dias`;
- por=compra: o dia da compra em Brasília (23:30 de Brasília é o mesmo dia, não o seguinte), o
  SKU/Produto na ordem dos itens (", " e " | "), o maior total e o dia do envio;
- por=envio: o dia do envio (em_andamento_data), como a Logística › Notas fiscais;
- a loja sem cadastro de NF continua fora; o pedido excluído continua fora;
- período: obrigatório com `por`, De depois de Até e mais de 62 dias dão 422;
- o teto da lista sobe para 10.000 (a barra manda o período inteiro);
- sem a permissão do Faturamento NF: 403, como antes;
- nada é gravado (a contagem das tabelas não muda).
Depois da revisão:
- sem `por`, o `limit` acima de 2000 dá o MESMO 422 de antes (o teto novo só vale com `por`);
- data fora de 2000–2100 (ex.: 9999-12-31) dá 422, nunca erro 500;
- a linha "excluido" de um pedido reimportado não entra no SKU/Produto;
- cerca de equipe: SKU, Produto e Valor só dos pedidos das lojas da equipe (a mesma cerca da
  Logística › Notas fiscais); dos outros saem vazios, e as linhas são as mesmas de antes.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BlingOrder,
    NfFaturador,
    NfFaturamento,
    SituacaoBling,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)

CHAVES_DE_ANTES = {
    "data",
    "pedido_bling",
    "pedido_marketplace",
    "plataforma",
    "conta",
    "status_bling",
    "status_faturamento",
    "erro_faturamento",
    "status_etiqueta",
    "erro_etiqueta",
    "status_impressao",
    "erro_impressao",
    # M-772 (Prévia 144): o código da plataforma da conta vai em toda linha (a chave do filtro da
    # tela); `plataforma` é o Nome de Cadastros › Contas › Plataforma.
    "plataforma_codigo",
}
CHAVES_NOVAS = {"sku", "produto", "valor", "data_envio"}


async def _usuario(db: AsyncSession, papel: UserRole) -> User:
    email = f"m807-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=papel, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    return await _usuario(db, UserRole.ADMIN)


@pytest_asyncio.fixture
async def normal(db: AsyncSession) -> User:
    return await _usuario(db, UserRole.USER)


async def _cenario(db: AsyncSession, dono: User) -> None:
    sit = SituacaoBling(id=999807, nome="Em andamento")
    db.add(sit)
    fat = NfFaturador(nome="bling avulso m807", modo="bling")
    db.add(fat)
    await db.flush()
    db.add(
        StoreInfo(
            user_id=dono.id,
            platform="shopee",
            account_name="kfa",
            bling_store_id="807001",
            nf_faturador_id=fat.id,
        )
    )
    db.add(StoreInfo(user_id=dono.id, platform="ml", account_name="sem-nf", bling_store_id="807002"))
    await db.flush()

    def pedido(numero, data, *, envio=None, loja="807001", itens=(("b009.18", "Mala Lisa M2 18 - Preto"),),
               total=158.96, situacao=None, numeroloja=None):
        for i, (sku, nome) in enumerate(itens):
            db.add(
                BlingOrder(
                    bling_id=int(numero),
                    numero=numero,
                    numeroloja=numeroloja,
                    data=data,
                    em_andamento_data=envio,
                    loja=loja,
                    situacao=situacao if situacao is not None else str(sit.id),
                    total=total,
                    item_index=i,
                    item_codigo=sku,
                    item_descricao=nome,
                )
            )

    # 11/12 23:30 de Brasília = 12/12 02:30 em UTC: é do dia 11 para quem filtra pelo dia da compra.
    pedido("313988", datetime(2026, 12, 12, 2, 30, tzinfo=UTC), envio=date(2026, 12, 11),
           numeroloja="261212N6U2QYYS")
    # dois itens, comprado em 05/12 e enviado em 11/12
    pedido("313989", datetime(2026, 12, 5, 15, 0, tzinfo=UTC), envio=date(2026, 12, 11),
           itens=(("a001", "Item A"), ("b002", "Item B")), total=300)
    # comprado em 11/12 e ainda não enviado
    pedido("313990", datetime(2026, 12, 11, 15, 0, tzinfo=UTC), envio=None)
    # 12/12 de Brasília (fora do 11/12)
    pedido("313991", datetime(2026, 12, 12, 3, 30, tzinfo=UTC), envio=None)
    # loja sem cadastro de NF e pedido excluído: fora, como antes
    pedido("313992", datetime(2026, 12, 11, 15, 0, tzinfo=UTC), envio=date(2026, 12, 11), loja="807002")
    pedido("313993", datetime(2026, 12, 11, 15, 0, tzinfo=UTC), envio=date(2026, 12, 11), situacao="excluido")
    await db.commit()


async def _contagens(db: AsyncSession) -> tuple[int, int, int]:
    return (
        await db.scalar(select(func.count()).select_from(BlingOrder)),
        await db.scalar(select(func.count()).select_from(StoreInfo)),
        await db.scalar(select(func.count()).select_from(NfFaturamento)),
    )


@pytest.mark.asyncio
async def test_sem_por_e_a_linha_de_antes(
    db: AsyncSession, client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    await _cenario(db, admin)
    # o 313990 foi comprado "agora" para a janela de dias: troca a data para hoje
    bo = (await db.execute(select(BlingOrder).where(BlingOrder.numero == "313990"))).scalars().one()
    bo.data = datetime.now(UTC)
    await db.commit()
    r = await client.get("/api/nf-cadastro/faturamento?dias=7&limit=2000")
    assert r.status_code == 200, r.text
    linhas = {x["pedido_bling"]: x for x in r.json()}
    assert "313990" in linhas
    for x in linhas.values():
        assert set(x) == CHAVES_DE_ANTES, "sem `por`: só as chaves de antes"
    assert "313992" not in linhas and "313993" not in linhas


@pytest.mark.asyncio
async def test_por_compra_dia_de_brasilia_e_itens(
    db: AsyncSession, client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    await _cenario(db, admin)
    antes = await _contagens(db)
    r = await client.get("/api/nf-cadastro/faturamento?por=compra&de=2026-12-11&ate=2026-12-11&limit=10000")
    assert r.status_code == 200, r.text
    linhas = {x["pedido_bling"]: x for x in r.json()}
    assert set(linhas) == {"313988", "313990"}, "11/12 de Brasília; sem a loja sem NF nem o excluído"
    a = linhas["313988"]
    assert set(a) == CHAVES_DE_ANTES | CHAVES_NOVAS
    assert a["data"] == "2026-12-11", "23:30 de Brasília é dia 11"
    assert a["pedido_marketplace"] == "261212N6U2QYYS"
    assert a["plataforma"] == "Shopee" and a["conta"] == "kfa"
    assert (a["sku"], a["produto"], a["valor"], a["data_envio"]) == (
        "b009.18", "Mala Lisa M2 18 - Preto", 158.96, "2026-12-11")
    assert a["status_faturamento"] == "pendente"
    b = linhas["313990"]
    assert b["data_envio"] is None, "ainda não enviado"
    assert b["sku"] == "b009.18"

    # período de 7 dias: o de dois itens entra, na ordem dos itens
    r = await client.get("/api/nf-cadastro/faturamento?por=compra&de=2026-12-05&ate=2026-12-11")
    linhas = {x["pedido_bling"]: x for x in r.json()}
    assert set(linhas) == {"313988", "313989", "313990"}
    c = linhas["313989"]
    assert (c["sku"], c["produto"], c["valor"]) == ("a001, b002", "Item A | Item B", 300.0)
    # ordem: dia da compra mais novo primeiro
    assert [x["pedido_bling"] for x in r.json()][-1] == "313989"
    assert await _contagens(db) == antes, "nada é gravado"


@pytest.mark.asyncio
async def test_por_envio_como_a_notas_fiscais(
    db: AsyncSession, client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    await _cenario(db, admin)
    r = await client.get("/api/nf-cadastro/faturamento?por=envio&de=2026-12-11&ate=2026-12-11")
    assert r.status_code == 200, r.text
    linhas = {x["pedido_bling"]: x for x in r.json()}
    # os enviados em 11/12 (o 313989 foi comprado em 05/12); a loja sem NF e o excluído seguem fora
    assert set(linhas) == {"313988", "313989"}
    assert linhas["313989"]["data"] == "2026-12-05", "a Data da linha é a da compra"
    assert linhas["313989"]["data_envio"] == "2026-12-11"
    r = await client.get("/api/nf-cadastro/faturamento?por=envio&de=2026-12-12&ate=2026-12-12")
    assert r.json() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "consulta,codigo",
    [
        ("por=compra", "periodo_obrigatorio"),
        ("por=envio&de=2026-12-11", "periodo_obrigatorio"),
        ("por=compra&de=2026-12-11&ate=2026-12-10", "periodo_invalido"),
        ("por=compra&de=2026-10-01&ate=2026-12-11", "periodo_muito_longo"),
    ],
)
async def test_periodo_invalido(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None], consulta: str, codigo: str
):
    auth_as(admin)
    r = await client.get(f"/api/nf-cadastro/faturamento?{consulta}")
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == codigo


@pytest.mark.asyncio
async def test_62_dias_vale_e_o_teto_e_10000(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    r = await client.get("/api/nf-cadastro/faturamento?por=envio&de=2026-10-10&ate=2026-12-11&limit=10000")
    assert r.status_code == 200, r.text
    r = await client.get("/api/nf-cadastro/faturamento?por=envio&de=2026-12-10&ate=2026-12-11&limit=10001")
    assert r.status_code == 422
    r = await client.get("/api/nf-cadastro/faturamento?por=ontem&de=2026-12-10&ate=2026-12-11")
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_sem_permissao_continua_403(
    client: AsyncClient, normal: User, auth_as: Callable[[User | None], None]
):
    auth_as(normal)
    r = await client.get("/api/nf-cadastro/faturamento?por=compra&de=2026-12-11&ate=2026-12-11")
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_sem_por_o_limite_e_o_de_antes(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    assert (await client.get("/api/nf-cadastro/faturamento?dias=7&limit=2000")).status_code == 200
    r = await client.get("/api/nf-cadastro/faturamento?dias=7&limit=2001")
    assert r.status_code == 422
    # o mesmo corpo que o Query(le=2000) dava antes da M-807
    assert r.json()["detail"] == [
        {
            "type": "less_than_equal",
            "loc": ["query", "limit"],
            "msg": "Input should be less than or equal to 2000",
            "input": "2001",
            "ctx": {"le": 2000},
        }
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "consulta",
    [
        "por=compra&de=2026-12-11&ate=9999-12-31",
        "por=envio&de=9999-12-30&ate=9999-12-31",
        "por=compra&de=1900-01-01&ate=1900-01-02",
    ],
)
async def test_data_fora_do_razoavel_da_422_e_nao_500(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None], consulta: str
):
    auth_as(admin)
    r = await client.get(f"/api/nf-cadastro/faturamento?{consulta}")
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] == "periodo_invalido"


@pytest.mark.asyncio
async def test_linha_excluida_de_pedido_reimportado_nao_entra_no_sku(
    db: AsyncSession, client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    await _cenario(db, admin)
    # o 313988 foi excluído e reimportado: a linha velha fica "excluido" com outro bling_id
    db.add(
        BlingOrder(
            bling_id=313988000,
            numero="313988",
            data=datetime(2026, 12, 12, 2, 30, tzinfo=UTC),
            em_andamento_data=date(2026, 12, 11),
            loja="807001",
            situacao="excluido",
            total=999,
            item_index=0,
            item_codigo="velho.01",
            item_descricao="Item velho",
        )
    )
    await db.commit()
    r = await client.get("/api/nf-cadastro/faturamento?por=compra&de=2026-12-11&ate=2026-12-11")
    a = {x["pedido_bling"]: x for x in r.json()}["313988"]
    assert (a["sku"], a["produto"], a["valor"]) == ("b009.18", "Mala Lisa M2 18 - Preto", 158.96)


@pytest.mark.asyncio
async def test_cerca_de_equipe_no_sku_produto_e_valor(
    db: AsyncSession, client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    await _cenario(db, admin)
    # uma loja da equipe 807, também com cadastro de NF
    fat = (await db.execute(select(NfFaturador))).scalars().first()
    db.add(
        StoreInfo(
            user_id=admin.id,
            platform="ml",
            account_name="da-equipe",
            bling_store_id="807003",
            nf_faturador_id=fat.id,
            sales_team=807,
        )
    )
    db.add(
        BlingOrder(
            bling_id=313994,
            numero="313994",
            data=datetime(2026, 12, 11, 15, 0, tzinfo=UTC),
            em_andamento_data=date(2026, 12, 11),
            loja="807003",
            situacao="999807",
            total=50,
            item_index=0,
            item_codigo="c003",
            item_descricao="Item da equipe",
        )
    )
    email = f"m807-eq-{uuid.uuid4().hex[:6]}@davinci-test.com"
    da_equipe = User(
        open_id=f"email:{email}",
        email=email,
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions={"nf_faturamento": {"view": True, "edit": False, "delete": False}},
        sales_teams=[807],
    )
    db.add(da_equipe)
    await db.commit()

    auth_as(admin)
    do_admin = {x["pedido_bling"]: x for x in (await client.get(
        "/api/nf-cadastro/faturamento?por=envio&de=2026-12-11&ate=2026-12-11")).json()}
    assert do_admin["313988"]["sku"] == "b009.18" and do_admin["313994"]["sku"] == "c003"

    auth_as(da_equipe)
    r = await client.get("/api/nf-cadastro/faturamento?por=envio&de=2026-12-11&ate=2026-12-11")
    assert r.status_code == 200, r.text
    linhas = {x["pedido_bling"]: x for x in r.json()}
    # as mesmas linhas de antes (o Faturamento nunca teve cerca de equipe)...
    assert set(linhas) == set(do_admin)
    # ...mas o conteúdo do pedido só da loja da equipe
    assert (linhas["313994"]["sku"], linhas["313994"]["produto"], linhas["313994"]["valor"]) == (
        "c003", "Item da equipe", 50.0)
    for numero in ("313988", "313989"):
        assert (linhas[numero]["sku"], linhas[numero]["produto"], linhas[numero]["valor"]) == (None, None, None)
        assert linhas[numero]["data_envio"] == "2026-12-11", "o dia do envio sai sempre (só ordena)"
