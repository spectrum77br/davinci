"""M-1033 (Prévia 184, 17/12/2026): Lives — o Usuário da live (created_by) escolhido na janela, a
lista leve de usuários ativos e o apresentador fora da API.

Só dados de mentira (nomes inventados).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.models import MarketingLive
from app.models.base import Base
from app.models.user import UserRole, UserStatus
from app.routers import marketing_lives as rota
from app.services.pedido_transicoes import chave_az

API = "/api/marketing/lives"
SHOPEE = "https://live.shopee.com.br/share?from=live&session=1033"


@pytest.fixture(scope="module", autouse=True)
def _monta_router():
    from app.main import app

    if not any(getattr(r, "path", "").startswith(API) for r in app.routes):
        app.include_router(rota.router)


async def _pessoa(db, make_user, nome: str, **kw):
    u = await make_user(**kw)
    u.name = nome
    await db.commit()
    await db.refresh(u)
    return u


async def test_post_sem_usuario_e_quem_esta_logado(db, make_user, auth_as, client):
    eu = await _pessoa(db, make_user, "Zélia Teste", role=UserRole.ADMIN)
    auth_as(eu)
    r = await client.post(API, json={"link": SHOPEE})
    assert r.status_code == 201, r.text
    live = r.json()
    assert live["created_by"] == str(eu.id)
    assert live["created_by_nome"] == "Zélia Teste"
    assert "apresentador" not in live


async def test_post_com_usuario_escolhido(db, make_user, auth_as, client):
    eu = await _pessoa(db, make_user, "Ana Teste", role=UserRole.ADMIN)
    outro = await _pessoa(db, make_user, "Bruno Teste")
    auth_as(eu)
    r = await client.post(API, json={"link": SHOPEE, "usuario_id": str(outro.id)})
    assert r.status_code == 201, r.text
    assert r.json()["created_by"] == str(outro.id)
    assert r.json()["created_by_nome"] == "Bruno Teste"
    row = await db.get(MarketingLive, r.json()["id"])
    await db.refresh(row)
    assert row.created_by == outro.id


async def test_patch_troca_o_usuario_e_o_get_mostra(db, make_user, auth_as, client):
    eu = await _pessoa(db, make_user, "Carla Teste", role=UserRole.ADMIN)
    outro = await _pessoa(db, make_user, "Diego Teste")
    auth_as(eu)
    live = (await client.post(API, json={"link": SHOPEE})).json()
    assert live["created_by_nome"] == "Carla Teste"

    r = await client.patch(f"{API}/{live['id']}", json={"usuario_id": str(outro.id)})
    assert r.status_code == 200, r.text
    assert r.json()["created_by"] == str(outro.id)
    assert r.json()["created_by_nome"] == "Diego Teste"

    lista = (await client.get(API)).json()
    achada = next(x for x in lista if x["id"] == live["id"])
    assert achada["created_by"] == str(outro.id)
    assert achada["created_by_nome"] == "Diego Teste"

    # PATCH de outro campo devolve o nome também (antes vinha sem).
    r = await client.patch(f"{API}/{live['id']}", json={"observacao": "x"})
    assert r.status_code == 200 and r.json()["created_by_nome"] == "Diego Teste"


async def test_regravar_devolve_o_nome(db, make_user, auth_as, client):
    eu = await _pessoa(db, make_user, "Elisa Teste", role=UserRole.ADMIN)
    auth_as(eu)
    live = (await client.post(API, json={"link": SHOPEE})).json()
    row = await db.get(MarketingLive, live["id"])
    row.status = "erro"
    row.erro = "teste"
    await db.commit()
    r = await client.post(f"{API}/{live['id']}/regravar")
    assert r.status_code == 200, r.text
    assert r.json()["created_by_nome"] == "Elisa Teste"
    assert r.json()["created_by"] == str(eu.id)


async def test_usuario_inexistente_ou_inativo_da_422(db, make_user, auth_as, client):
    eu = await _pessoa(db, make_user, "Fábio Teste", role=UserRole.ADMIN)
    inativo = await _pessoa(db, make_user, "Gil Teste", status=UserStatus.SUSPENDED)
    excluido = await _pessoa(db, make_user, "Hugo Teste")
    excluido.disabled_at = datetime.now(UTC)
    await db.commit()
    auth_as(eu)
    for uid in (uuid4(), inativo.id, excluido.id):
        r = await client.post(API, json={"link": SHOPEE, "usuario_id": str(uid)})
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["code"] == "usuario_invalido"
    live = (await client.post(API, json={"link": SHOPEE})).json()
    for uid in (uuid4(), inativo.id, excluido.id, None):
        r = await client.patch(f"{API}/{live['id']}", json={"usuario_id": uid and str(uid)})
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["code"] == "usuario_invalido"
    row = await db.get(MarketingLive, live["id"])
    await db.refresh(row)
    assert row.created_by == eu.id


async def test_apresentador_fora_da_api(db, make_user, auth_as, client):
    """Mandar `apresentador` não grava nada; a coluna fica no banco com o que já tinha."""
    eu = await _pessoa(db, make_user, "Iara Teste", role=UserRole.ADMIN)
    auth_as(eu)
    live = (await client.post(API, json={"link": SHOPEE, "apresentador": "Novo"})).json()
    tabela = f'"{Base.metadata.schema}".marketing_lives'
    ler = text(f"SELECT apresentador FROM {tabela} WHERE id = :i")  # noqa: S608
    assert await db.scalar(ler, {"i": live["id"]}) is None
    await db.execute(
        text(f"UPDATE {tabela} SET apresentador = 'Guardado' WHERE id = :i"),  # noqa: S608
        {"i": live["id"]},
    )
    await db.commit()
    r = await client.patch(f"{API}/{live['id']}", json={"apresentador": "Outro"})
    assert r.status_code == 200 and "apresentador" not in r.json()
    assert await db.scalar(ler, {"i": live["id"]}) == "Guardado"
    assert all("apresentador" not in x for x in (await client.get(API)).json())


async def test_lista_de_usuarios(db, make_user, auth_as, client):
    so_lives = await _pessoa(
        db, make_user, "beatriz Teste", permissions={"marketing_lives": {"view": True}}
    )
    await _pessoa(db, make_user, "Álvaro Teste")
    await _pessoa(db, make_user, "Inativo Teste", status=UserStatus.SUSPENDED)
    sem = await _pessoa(db, make_user, "Sem Acesso Teste")
    auth_as(so_lives)
    r = await client.get(f"{API}/usuarios")
    assert r.status_code == 200, r.text
    nomes = [x["nome"] for x in r.json()]
    assert "Inativo Teste" not in nomes
    assert {"Álvaro Teste", "beatriz Teste", "Sem Acesso Teste"} <= set(nomes)
    assert nomes == sorted(nomes, key=chave_az)
    assert all(set(x) == {"id", "nome"} for x in r.json())
    assert nomes.index("Álvaro Teste") < nomes.index("beatriz Teste")

    auth_as(sem)
    assert (await client.get(f"{API}/usuarios")).status_code == 403
