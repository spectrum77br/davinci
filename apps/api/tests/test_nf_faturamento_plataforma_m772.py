"""M-772 (11/12/2026) — NF › Faturamento (GET /api/nf-cadastro/faturamento) segue o cadastro de
Plataformas (services/plataformas.py, M-756).

Saiu o VALUES fixo de 8 nomes do SQL do Painel. Cada linha leva:
- `plataforma_codigo`: o `store_info.platform` da loja normalizado ('mercadolivre' → 'ml',
  minúsculo e sem espaço) — a chave do filtro da tela;
- `plataforma`: o Nome do cadastro; fora do cadastro, o initcap(platform) de antes (nada some).

O cadastro é o de mentira do teste (`cadastro`): as 11 de hoje, que cada teste renomeia ou amplia;
a rota lê o cadastro uma vez por chamada. Só dados FALSOS; nada gravado.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import BlingOrder, NfFaturador, StoreInfo, User, UserRole, UserStatus
from app.services import nf_falta_duimp_ncm
from app.services.plataformas import RESERVA_PLATAFORMAS

_PAINEL = "/api/nf-cadastro/faturamento"

# store_info.platform → (plataforma_codigo, plataforma) com o cadastro de hoje.
LOJAS = {
    "mercadolivre": ("ml", "ML"),  # o apelido: antes, "Mercadolivre" (initcap)
    "ml": ("ml", "ML"),  # antes, "Mercado Livre" (o VALUES)
    "shopee": ("shopee", "Shopee"),
    "tiktok": ("tiktok", "TikTok"),
    "aliexpress": ("aliexpress", "AliExpress"),
    "carrefour": ("carrefour", "Carrefour"),  # antes, initcap
    "netshoes": ("netshoes", "Netshoes"),
    "site": ("site", "Site"),
    "Mercado Livre": ("ml", "ML"),  # com espaço e maiúsculas: o mesmo código
    "loja nova": ("lojanova", "Loja Nova"),  # fora do cadastro: o initcap de antes
    "XYZ": ("xyz", "Xyz"),  # fora do cadastro: o initcap de antes
}


@pytest.fixture
def cadastro(monkeypatch):
    """O cadastro de Plataformas de mentira no lugar da leitura do banco; `lidas` conta as
    leituras."""
    from app.routers import nf as rota

    estado = {"lista": [dict(p) for p in RESERVA_PLATAFORMAS], "lidas": 0}

    async def _ler(session=None):
        assert session is not None, "a rota passa a sessão dela"
        estado["lidas"] += 1
        return [dict(p) for p in estado["lista"]]

    monkeypatch.setattr(rota, "plataformas_do_cadastro", _ler)
    return estado


@pytest.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.fixture
def chaves_desligadas(monkeypatch):
    monkeypatch.setattr(get_settings(), "nf_exigir_duimp", "desligado")
    monkeypatch.setattr(get_settings(), "nf_exigir_ncm", "desligado")


async def _lojas_com_pedido(db: AsyncSession, admin: User) -> dict[str, str]:
    """Uma loja (com faturador de NF) e um pedido por platform de LOJAS: {platform: número}."""
    fat = NfFaturador(nome=f"fat-{uuid.uuid4().hex[:6]}", modo="bling")
    db.add(fat)
    await db.flush()
    numeros: dict[str, str] = {}
    for i, platform in enumerate(LOJAS):
        loja = str(772100 + i)
        db.add(
            StoreInfo(
                user_id=admin.id,
                platform=platform,
                account_name=f"conta-{i}",
                bling_store_id=loja,
                nf_faturador_id=fat.id,
            )
        )
        numeros[platform] = str(7720000 + i)
        db.add(BlingOrder(numero=numeros[platform], data=datetime.now(UTC), loja=loja))
    await db.commit()
    return numeros


async def test_m772_codigo_e_nome_do_cadastro_e_initcap_fora_dele(
    db, client, admin, auth_as, cadastro, chaves_desligadas
):
    numeros = await _lojas_com_pedido(db, admin)
    auth_as(admin)

    r = await client.get(_PAINEL, params={"limit": 2000})

    assert r.status_code == 200, r.text
    linhas = {x["pedido_bling"]: x for x in r.json()}
    for platform, esperado in LOJAS.items():
        x = linhas[numeros[platform]]
        assert (x["plataforma_codigo"], x["plataforma"]) == esperado, platform
        assert "bloqueio" not in x, "chaves desligadas: a linha de antes (sem o campo)"
    assert cadastro["lidas"] == 1, "o cadastro lido uma vez por chamada"


async def test_m772_nome_renomeado_e_plataforma_nova_no_cadastro(
    db, client, admin, auth_as, cadastro, chaves_desligadas
):
    numeros = await _lojas_com_pedido(db, admin)
    for p in cadastro["lista"]:
        if p["codigo"] == "ml":
            p["nome"] = "Mercado Livre BR"
    cadastro["lista"].append(
        {"codigo": "lojanova", "nome": "Loja Nova Oficial", "ordem": 12, "simbolo": ""}
    )
    auth_as(admin)

    linhas = {x["pedido_bling"]: x for x in (await client.get(_PAINEL)).json()}

    def ver(platform):
        x = linhas[numeros[platform]]
        return (x["plataforma_codigo"], x["plataforma"])

    # O nome segue o cadastro; o código (a chave) não muda.
    assert ver("mercadolivre") == ("ml", "Mercado Livre BR")
    assert ver("ml") == ("ml", "Mercado Livre BR")
    assert ver("Mercado Livre") == ("ml", "Mercado Livre BR")
    assert ver("loja nova") == ("lojanova", "Loja Nova Oficial")
    assert ver("XYZ") == ("xyz", "Xyz")
    assert ver("carrefour") == ("carrefour", "Carrefour")


async def test_m772_com_as_chaves_ligadas_a_linha_leva_o_codigo_e_o_bloqueio(
    db, client, admin, auth_as, cadastro, monkeypatch
):
    numeros = await _lojas_com_pedido(db, admin)
    bloqueado = numeros["mercadolivre"]

    class _Bloqueio:
        def painel(self):
            return {"modo": "ativo", "texto": "Falta o NCM: dg1021.pi", "skus": ["dg1021.pi"]}

    class _Avaliacao:
        def bloqueio(self, numero):
            return _Bloqueio() if numero == bloqueado else None

    async def _avaliar(session, numeros_, *, modos=None, avisar=True):
        assert avisar is False
        return _Avaliacao()

    monkeypatch.setattr(
        nf_falta_duimp_ncm, "modos_em_vigor", lambda: nf_falta_duimp_ncm.Modos(ncm="ativo")
    )
    monkeypatch.setattr(nf_falta_duimp_ncm, "avaliar", _avaliar)
    auth_as(admin)

    linhas = {x["pedido_bling"]: x for x in (await client.get(_PAINEL)).json()}

    x = linhas[bloqueado]
    assert (x["plataforma_codigo"], x["plataforma"]) == ("ml", "ML")
    assert x["bloqueio"] == {
        "modo": "ativo",
        "texto": "Falta o NCM: dg1021.pi",
        "skus": ["dg1021.pi"],
    }
    y = linhas[numeros["XYZ"]]
    assert (y["plataforma_codigo"], y["plataforma"], y["bloqueio"]) == ("xyz", "Xyz", None)
