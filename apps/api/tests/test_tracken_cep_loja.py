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
from datetime import UTC, date, datetime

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
    assert lista[str(mudou.id)]["cep_divergente"] == {"bling": "02730-020", "entrega": "02849-020"}
    for outro in (igual, sem_loja, so_loja):
        assert lista[str(outro.id)]["cep_divergente"] is None
