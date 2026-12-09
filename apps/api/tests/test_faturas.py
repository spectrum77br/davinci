"""Faturas CRUD (admin-only) + contador de vencimento da sidebar.

A feature: aba Faturas no Admin guarda assinaturas/planos recorrentes (ex.:
plano de 12 meses do Higgsfield). Só admin gerencia. `vencendo-count` alimenta
a bolinha vermelha na sidebar (data_vencimento <= hoje+1).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.security import senha_extra
from app.models import User, UserRole, UserStatus


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def normal(db: AsyncSession) -> User:
    email = f"usr-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.mark.asyncio
async def test_crud_lifecycle(
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
):
    auth_as(admin)
    client.headers["X-Valuation-Token"] = senha_extra.fazer_token("valuation")[0]
    venc = (date.today() + timedelta(days=30)).isoformat()

    # Cria.
    r = await client.post(
        "/api/faturas",
        json={
            "servico": "Higgsfield",
            "plano": "Plano 12 meses",
            "valor": 300.5,
            "data_vencimento": venc,
        },
    )
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    assert r.json()["servico"] == "Higgsfield"
    assert r.json()["data_vencimento"] == venc

    # Lista.
    r = await client.get("/api/faturas")
    assert any(f["id"] == fid for f in r.json())

    # Edita (renova pro próximo ciclo).
    novo = (date.today() + timedelta(days=395)).isoformat()
    r = await client.patch(f"/api/faturas/{fid}", json={"data_vencimento": novo})
    assert r.status_code == 200
    assert r.json()["data_vencimento"] == novo

    # Remove.
    r = await client.delete(f"/api/faturas/{fid}")
    assert r.status_code == 204
    r = await client.get("/api/faturas")
    assert not any(f["id"] == fid for f in r.json())


@pytest.mark.asyncio
async def test_detalhes_round_trip(
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
):
    """`detalhes` é coluna separada do provedor (servico). Persiste no create,
    volta na lista e no patch; string vazia vira NULL."""
    auth_as(admin)
    client.headers["X-Valuation-Token"] = senha_extra.fazer_token("valuation")[0]
    venc = (date.today() + timedelta(days=30)).isoformat()

    r = await client.post(
        "/api/faturas",
        json={
            "servico": "Hostinguer",
            "detalhes": "hadken.com\ngestaoestoque.com",
            "data_vencimento": venc,
        },
    )
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    assert r.json()["servico"] == "Hostinguer"
    assert r.json()["detalhes"] == "hadken.com\ngestaoestoque.com"

    r = await client.get("/api/faturas")
    row = next(f for f in r.json() if f["id"] == fid)
    assert row["detalhes"] == "hadken.com\ngestaoestoque.com"

    # Patch atualiza os detalhes.
    r = await client.patch(f"/api/faturas/{fid}", json={"detalhes": "novo.com"})
    assert r.status_code == 200
    assert r.json()["detalhes"] == "novo.com"

    # String vazia/espacos → NULL.
    r = await client.patch(f"/api/faturas/{fid}", json={"detalhes": "   "})
    assert r.status_code == 200
    assert r.json()["detalhes"] is None


@pytest.mark.asyncio
async def test_vencendo_count(
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
):
    """Conta só as que vencem até amanhã (hoje+1). Uma daqui a 10 dias fica
    de fora."""
    auth_as(admin)
    client.headers["X-Valuation-Token"] = senha_extra.fazer_token("valuation")[0]
    for dias in (-2, 0, 1, 10):  # vencida, hoje, amanhã (contam), 10d (não)
        r = await client.post(
            "/api/faturas",
            json={
                "servico": f"svc-{dias}",
                "data_vencimento": (date.today() + timedelta(days=dias)).isoformat(),
            },
        )
        assert r.status_code == 201, r.text

    r = await client.get("/api/faturas/vencendo-count")
    assert r.status_code == 200
    assert r.json()["count"] == 3


@pytest.mark.asyncio
async def test_non_admin_forbidden(
    client: AsyncClient,
    normal: User,
    auth_as: Callable[[User | None], None],
):
    auth_as(normal)
    r = await client.get("/api/faturas")
    assert r.status_code == 403
    r = await client.post(
        "/api/faturas",
        json={"servico": "x", "data_vencimento": date.today().isoformat()},
    )
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_patch_not_found(
    client: AsyncClient,
    admin: User,
    auth_as: Callable[[User | None], None],
):
    auth_as(admin)
    client.headers["X-Valuation-Token"] = senha_extra.fazer_token("valuation")[0]
    r = await client.patch(
        f"/api/faturas/{uuid.uuid4()}", json={"servico": "z"}
    )
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "fatura_not_found"


@pytest.mark.asyncio
async def test_contas_protegidas_ate_para_admin(client, admin, auth_as):
    auth_as(admin)
    uid = uuid.uuid4()
    for method, url in [
        ("GET", "/api/faturas"),
        ("POST", "/api/faturas"),
        ("PATCH", f"/api/faturas/{uid}"),
        ("DELETE", f"/api/faturas/{uid}"),
        ("POST", "/api/faturas/excluir-varios"),
    ]:
        r = await client.request(method, url, json={})
        assert r.status_code == 401, (method, url, r.text)
        assert r.json()["detail"]["code"] == "valuation_locked"
    r = await client.get("/api/faturas", headers={"X-Valuation-Token": senha_extra.fazer_token("empresas")[0]})
    assert r.status_code == 401
    assert (await client.get("/api/faturas/vencendo-count")).json() == {"count": 0}


@pytest.mark.asyncio
async def test_validacao_de_servico_e_limite_de_valor(client, admin, auth_as):
    auth_as(admin)
    client.headers["X-Valuation-Token"] = senha_extra.fazer_token("valuation")[0]
    dados = {"servico": " Serviço ", "data_vencimento": "2030-12-31", "valor": "9999999999.99"}
    criada = await client.post("/api/faturas", json=dados)
    assert criada.status_code == 201
    fatura = criada.json()
    assert fatura["servico"] == "Serviço"
    assert fatura["valor"] == "9999999999.99"

    destino = "/api/faturas/" + fatura["id"]
    for campo, valor in (
        ("servico", "   "), ("servico", None), ("data_vencimento", None), ("valor", "0.001"),
        ("valor", "10000000000"), ("valor", "-10000000000"),
    ):
        invalida = {campo: valor}
        assert (await client.post("/api/faturas", json={**dados, **invalida})).status_code == 422
        assert (await client.patch(destino, json=invalida)).status_code == 422
    assert (await client.get("/api/faturas")).json() == [fatura]
    assert (await client.patch(destino, json={"valor": "-0.01"})).json()["valor"] == "-0.01"
    assert (await client.patch(destino, json={"valor": None})).json()["valor"] is None
