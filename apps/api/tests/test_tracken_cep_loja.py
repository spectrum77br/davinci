"""Aba Flex › Tracken com os dois CEPs (dono, 30/11/2026 — pedido 311099).

O cliente mudou o endereço na Shopee depois da compra: o Bling ficou com o CEP
antigo (02730-020) e a etiqueta saiu com o novo (02849-020). O Tracken só acha a
remessa com o CEP da etiqueta. `tracken.alvos` manda os dois (`cep_entrega` = o
que a loja diz, `cep` = o do Bling) e a linha da aba Flex traz o aviso quando
eles diferem. Nenhuma chamada externa.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, Logistica, PedidoCepLoja, User, UserRole, UserStatus
from app.services import tracken


@pytest.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _flex(db: AsyncSession, *, bling: str, loja: str, cep_bling: str | None) -> Logistica:
    linha = Logistica(
        plataforma="Shopee",
        pedido_bling=bling,
        pedido_marketplace=loja,
        rastreio="BR260456886286N",
        envio_flex=True,
        data=date.today(),
        meli_status={"order_status": "PROCESSED"},
        status_bling="Em digitação",
    )
    db.add(linha)
    if cep_bling is not None:
        db.add(BlingOrder(numero=bling, numeroloja=loja, cep_destino=cep_bling, item_index=0))
    await db.commit()
    await db.refresh(linha)
    return linha


@pytest.mark.asyncio
async def test_tracken_alvos_com_os_dois_ceps(
    client: AsyncClient,
    db: AsyncSession,
    admin: User,
    auth_as: Callable[[User | None], None],
):
    # 311099: o Bling com o CEP antigo, a loja (etiqueta) com o novo.
    mudou = await _flex(db, bling="311099", loja="261129H3YNSY25", cep_bling="02730020")
    igual = await _flex(db, bling="311100", loja="2611IGUAL", cep_bling="01001-000")
    sem_loja = await _flex(db, bling="311101", loja="2611SEMLOJA", cep_bling="06840050")
    so_loja = await _flex(db, bling="311102", loja="2611SOLOJA", cep_bling=None)
    db.add_all(
        [
            PedidoCepLoja(bling_id=27544911874, numero="311099", cep="02849020"),
            PedidoCepLoja(bling_id=27544911875, numero="311100", cep="01001000"),
            PedidoCepLoja(bling_id=27544911877, numero="311102", cep="04538133"),
        ]
    )
    await db.commit()

    alvos = {a.logistica_id: a for a in await tracken.alvos(db, datetime.now(UTC))}
    assert (alvos[mudou.id].cep_entrega, alvos[mudou.id].cep) == ("02849-020", "02730-020")
    assert (alvos[igual.id].cep_entrega, alvos[igual.id].cep) == ("01001-000", "01001-000")
    assert (alvos[sem_loja.id].cep_entrega, alvos[sem_loja.id].cep) == (None, "06840-050")
    assert (alvos[so_loja.id].cep_entrega, alvos[so_loja.id].cep) == ("04538-133", None)

    auth_as(admin)
    r = await client.get("/api/logistica/tracken/alvos")
    assert r.status_code == 200, r.text
    por_id = {a["logistica_id"]: a for a in r.json()}
    assert por_id[str(mudou.id)] == {
        "logistica_id": str(mudou.id),
        "pedido": "261129H3YNSY25",
        "rastreio": "BR260456886286N",
        "cep": "02730-020",
        "cep_entrega": "02849-020",
    }

    # A aba Flex: o aviso só na linha em que os dois diferem.
    lista = {x["id"]: x for x in (await client.get("/api/logistica?envio=flex")).json()}
    # NF automática desligada (o padrão dos testes): a dica não diz que a nota está segura.
    assert lista[str(mudou.id)]["cep_divergente"] == {
        "bling": "02730-020",
        "entrega": "02849-020",
        "nf_segura": False,
    }
    for outro in (igual, sem_loja, so_loja):
        assert lista[str(outro.id)]["cep_divergente"] is None


async def _flex_completo(
    db: AsyncSession,
    admin: User,
    *,
    bling: str,
    bling_id: int,
    plataforma_loja: str,
    plataforma_linha: str,
    loja: str,
    situacao: str = "6",
) -> Logistica:
    """Linha Flex + pedido do Bling numa loja ativa COM faturador (a régua do
    sweep da NF automática), Bling 02730-020 × loja 02849-020."""
    from app.models import NfFaturador, StoreInfo
    from app.security.cipher import encrypt

    fat = NfFaturador(
        nome=f"faturador {loja}", modo="bling", nf_cheia=True, sku_fonte="principal",
        nome_fonte="produto", ncm="4202.12.10", ads_power="perfil-A", usuario="user-a",
        senha_enc=encrypt("segredoA"),
    )
    db.add(fat)
    await db.flush()
    db.add(
        StoreInfo(
            user_id=admin.id, platform=plataforma_loja, account_name=f"conta {loja}",
            bling_store_id=loja, nf_faturador_id=fat.id,
        )
    )
    linha = Logistica(
        plataforma=plataforma_linha,
        pedido_bling=bling,
        pedido_marketplace=f"MK{bling}",
        rastreio=f"BR{bling}N",
        envio_flex=True,
        data=date.today(),
        meli_status={"order_status": "PROCESSED"},
        status_bling="Em aberto",
    )
    db.add(linha)
    db.add(
        BlingOrder(
            bling_id=bling_id, numero=bling, numeroloja=f"MK{bling}", cep_destino="02730020",
            item_index=0, loja=loja, situacao=situacao,
            data=datetime.now(UTC) - timedelta(days=1),
        )
    )
    db.add(PedidoCepLoja(bling_id=bling_id, numero=bling, cep="02849020"))
    await db.commit()
    await db.refresh(linha)
    return linha


@pytest.mark.asyncio
async def test_aba_flex_so_diz_que_a_nf_segura_quando_e_verdade(
    client: AsyncClient,
    db: AsyncSession,
    admin: User,
    auth_as: Callable[[User | None], None],
    monkeypatch: pytest.MonkeyPatch,
):
    """Revisão de 30/11: a dica do aviso dizia sempre "a NF automática do
    DaVinci segura o pedido em aberto", mas em produção NF_AUTO_ML=false — a
    nota do ML sai pelo robô do Eduardo, fora do nf_auto_enfileirar (12 das 21
    linhas Flex de 14 dias eram ML). `nf_segura` só quando a NF automática de
    fato segura: Shopee em aberto numa loja do sweep, sim; ML fora do sweep,
    não; pedido que já passou do "Em aberto" ou já tentado, não."""
    from app.config import get_settings
    from app.models import NfFaturamento

    s = get_settings()
    monkeypatch.setattr(s, "nf_auto_enfileirar", True)
    monkeypatch.setattr(s, "nf_auto_ml", False)
    monkeypatch.setattr(s, "nf_auto_ml_amazon", False)
    monkeypatch.setattr(s, "nf_segurar_cep_loja", True)
    shopee = await _flex_completo(
        db, admin, bling="311099", bling_id=27544911874, plataforma_loja="shopee",
        plataforma_linha="Shopee", loja="205925313",
    )
    ml = await _flex_completo(
        db, admin, bling="311200", bling_id=27544911900, plataforma_loja="ml",
        plataforma_linha="Mercado Livre", loja="205925400",
    )
    ja_saiu = await _flex_completo(
        db, admin, bling="311201", bling_id=27544911901, plataforma_loja="shopee",
        plataforma_linha="Shopee", loja="205925401", situacao="21",
    )
    tentado = await _flex_completo(
        db, admin, bling="311202", bling_id=27544911902, plataforma_loja="shopee",
        plataforma_linha="Shopee", loja="205925402",
    )
    db.add(NfFaturamento(pedido_bling="311202", status_faturamento="erro"))
    await db.commit()

    auth_as(admin)

    async def _segura() -> dict[str, bool]:
        r = await client.get("/api/logistica?envio=flex")
        assert r.status_code == 200, r.text
        por_id = {x["id"]: x for x in r.json()}
        out = {}
        linhas = {"shopee": shopee, "ml": ml, "ja_saiu": ja_saiu, "tentado": tentado}
        for nome, linha in linhas.items():
            aviso = por_id[str(linha.id)]["cep_divergente"]
            # O aviso aparece sempre; só a dica muda.
            assert (aviso["bling"], aviso["entrega"]) == ("02730-020", "02849-020")
            out[nome] = aviso["nf_segura"]
        return out

    assert await _segura() == {"shopee": True, "ml": False, "ja_saiu": False, "tentado": False}
    # Ligado o automático do ML, a NF dele também passa a segurar.
    monkeypatch.setattr(s, "nf_auto_ml", True)
    assert (await _segura())["ml"] is True
    # Chave de emergência do CEP (ou a NF automática) desligada: ninguém é segurado.
    monkeypatch.setattr(s, "nf_segurar_cep_loja", False)
    assert set((await _segura()).values()) == {False}
    monkeypatch.setattr(s, "nf_segurar_cep_loja", True)
    monkeypatch.setattr(s, "nf_auto_enfileirar", False)
    assert set((await _segura()).values()) == {False}
