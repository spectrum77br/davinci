"""M-766/M-767 (Harry, 11/12/2026): a Logística segue Cadastros › Plataforma. O filtro
da aba recebe o CÓDIGO (ml, shopee...) e casa o texto gravado em `logistica.plataforma`
pelo código, pelos apelidos de hoje e pelo Nome do cadastro. O texto gravado não muda.

M-771 (servidor): a chave da plataforma em Chamados também é o código do cadastro; os
robôs (~/robo-chamados) mandam ml/shopee/tiktok/amazon para /api/chamados/agent/*, que
usam `apelidos_da_plataforma` — o mesmo de antes (provado aqui)."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Logistica, User, UserRole
from app.models.plataforma import Plataforma
from app.services import chamados as svc_chamados
from app.services import logistica_rules as regras
from app.services import plataformas as svc_plataformas

# As 11 de hoje (a reserva da M-756).
CADASTRO = [(p["codigo"], p["nome"]) for p in svc_plataformas.RESERVA_PLATAFORMAS]


@pytest.fixture(autouse=True)
def _sem_leitura_guardada(monkeypatch):
    # Cada teste começa sem "a última leitura" do cadastro de outro teste.
    monkeypatch.setattr(svc_plataformas, "_ultima", None)


@pytest.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


def test_codigo_da_plataforma_reconhece_codigo_apelidos_e_nome():
    casos = {
        "Mercado Livre": "ml",
        "mercadolivre": "ml",
        "  mercado   LIVRE ": "ml",
        "ML": "ml",
        "Shopee": "shopee",
        "TikTok Shop": "tiktok",
        "tik tok": "tiktok",
        "Amazon": "amazon",
        "Temu": "temu",
        "Magalu": "magalu",  # pelo cadastro
        "AliExpress": "aliexpress",
        "Melhor Envio": None,
        "": None,
        None: None,
    }
    assert {t: regras.codigo_da_plataforma(t, CADASTRO) for t in casos} == casos
    # Sem o cadastro: só as 5 da Logística (com os apelidos de hoje).
    assert regras.codigo_da_plataforma("Magalu") is None
    assert regras.codigo_da_plataforma("Mercado Livre") == "ml"


def test_renomear_no_cadastro_vale_sem_publicar_codigo():
    renomeado = [("ml", "Meli Renomeado"), ("magalu", "Magazine Luiza")]
    assert regras.codigo_da_plataforma("Meli Renomeado", renomeado) == "ml"
    assert regras.codigo_da_plataforma("magazine  luíza", renomeado) == "magalu"
    # Os apelidos de hoje continuam valendo depois do rename.
    assert regras.codigo_da_plataforma("Mercado Livre", renomeado) == "ml"
    assert regras.textos_da_plataforma("ml", renomeado) == {
        "ml",
        "mercado livre",
        "mercadolivre",
        "meli renomeado",
    }
    assert regras.textos_da_plataforma("magalu", renomeado) == {"magalu", "magazine luiza"}
    assert regras.textos_da_plataforma("xyz", renomeado) == {"xyz"}


async def _aba(client: AsyncClient, valor: str, gravado: dict[str, str]) -> dict[str, str]:
    r = await client.get("/api/logistica", params={"plataforma": valor})
    assert r.status_code == 200, r.text
    return {c["pedido_bling"]: c["plataforma"] for c in r.json() if c["pedido_bling"] in gravado}


@pytest.mark.asyncio
async def test_aba_filtra_pelo_codigo_e_o_texto_gravado_nao_muda(
    client: AsyncClient, admin: User, db: AsyncSession
):
    gravado = {
        "766001": "Mercado Livre",
        "766002": "mercado livre",
        "766003": " ML",
        "766004": "Shopee",
        "766005": "Magalu",
        "766006": "Melhor Envio",
        "766007": "TikTok Shop",
    }
    db.add_all(
        [Logistica(pedido_bling=p, plataforma=t, meli_status={}) for p, t in gravado.items()]
    )
    await db.commit()

    assert await _aba(client, "ml", gravado) == {
        p: gravado[p] for p in ("766001", "766002", "766003")
    }
    assert await _aba(client, "ML", gravado) == await _aba(client, "ml", gravado)
    assert await _aba(client, "shopee", gravado) == {"766004": "Shopee"}
    assert await _aba(client, "magalu", gravado) == {"766005": "Magalu"}
    assert await _aba(client, "tiktok", gravado) == {"766007": "TikTok Shop"}
    # Valor que não é código: o texto exato, como antes.
    assert await _aba(client, "Melhor Envio", gravado) == {"766006": "Melhor Envio"}
    assert await _aba(client, "Mercado Livre", gravado) == {"766001": "Mercado Livre"}


@pytest.mark.asyncio
async def test_aba_segue_o_nome_renomeado_no_cadastro(
    client: AsyncClient, admin: User, db: AsyncSession
):
    """Renomear em Cadastros › Plataforma vale sem publicar código: o texto gravado
    com o Nome novo entra na aba do código."""
    for ordem, (codigo, nome) in enumerate(CADASTRO, 1):
        nome_novo = "Meli Renomeado" if codigo == "ml" else nome
        db.add(Plataforma(codigo=codigo, nome=nome_novo, ordem=ordem))
    gravado = {"766201": "Meli Renomeado", "766202": "Mercado Livre", "766203": "Shopee"}
    db.add_all(
        [Logistica(pedido_bling=p, plataforma=t, meli_status={}) for p, t in gravado.items()]
    )
    await db.commit()
    assert await _aba(client, "ml", gravado) == {
        "766201": "Meli Renomeado",
        "766202": "Mercado Livre",
    }


@pytest.mark.asyncio
async def test_flex_fica_so_na_aba_flex_pelo_codigo(
    client: AsyncClient, admin: User, db: AsyncSession
):
    """Quem vê o Flex (admin) não vê o pedido Flex nas abas ML/Shopee, agora casando
    pelo código (o mesmo resultado de antes)."""
    db.add_all(
        [
            Logistica(
                pedido_bling="766101", plataforma="mercado livre", meli_status={}, envio_flex=True
            ),
            Logistica(
                pedido_bling="766102", plataforma="Mercado Livre", meli_status={}, envio_flex=False
            ),
        ]
    )
    await db.commit()
    r = await client.get("/api/logistica", params={"plataforma": "ml"})
    pedidos = {c["pedido_bling"] for c in r.json()}
    assert "766101" not in pedidos and "766102" in pedidos


# ---------------------------------------------------------------- M-771 (servidor)


def test_chamados_chave_e_o_codigo_do_cadastro():
    casos = {
        "ml": "ml",
        "Mercado Livre": "ml",
        "mercadolivre": "ml",
        "meli": "ml",
        "TikTok": "tiktok",
        "tiktok shop": "tiktok",
        "Shopee": "shopee",
        "amazon": "amazon",
        "temu": "temu",
        "Magalu": "magalu",
        "melhor envio": "melhor envio",  # fora do cadastro: como antes
        " Melhor Envio ": "melhor envio",
        "": "",
        None: "",
    }
    assert {t: svc_chamados.plataforma_canonica(t, CADASTRO) for t in casos} == casos
    # Renomeado no cadastro: o Nome novo também é reconhecido.
    assert svc_chamados.plataforma_canonica("Meli Renomeado", [("ml", "Meli Renomeado")]) == "ml"


def test_robos_de_chamados_seguem_com_os_mesmos_apelidos():
    """Os robôs mandam plataforma ml/shopee/tiktok/amazon para /api/chamados/agent/*;
    essas rotas usam `apelidos_da_plataforma`, que NÃO mudou na M-771."""
    ml = ("ml", "mercado livre", "mercadolivre", "meli")
    assert svc_chamados.apelidos_da_plataforma("ml") == ml
    assert svc_chamados.apelidos_da_plataforma("Mercado Livre") == ml
    assert svc_chamados.apelidos_da_plataforma("tiktok") == ("tiktok", "tik tok", "tiktok shop")
    assert svc_chamados.apelidos_da_plataforma("shopee") == ("shopee",)
    assert svc_chamados.apelidos_da_plataforma("amazon") == ("amazon",)


def test_pos_venda_compara_a_canonica_dos_dois_lados():
    """O pós-venda por e-mail compara `plataforma_canonica` do chamado com a da loja:
    a chave nova ("ml" no lugar de "mercado livre") vale dos dois lados — o mesmo
    resultado de antes para todo par de textos gravados."""
    textos = ["ml", "Mercado Livre", "mercadolivre", "meli", "Shopee", "TikTok", "tiktok shop",
              "amazon", "melhor envio", "temu"]

    def antes(p):  # a canônica de antes da M-771
        p = (p or "").strip().lower()
        if p in svc_chamados.PLATAFORMA_ML:
            return "mercado livre"
        for nome, aceitas in svc_chamados.PLATAFORMAS_SELLER_CENTER.items():
            if p in aceitas:
                return nome
        return p

    for a in textos:
        for b in textos:
            igual_antes = antes(a) == antes(b)
            igual_agora = svc_chamados.plataforma_canonica(a) == svc_chamados.plataforma_canonica(b)
            assert igual_antes == igual_agora, (a, b)
