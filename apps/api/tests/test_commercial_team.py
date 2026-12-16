"""A Equipe da conta (1, 2, 3…; 03/11/2026).

Na LOJA anda junto com a equipe de vendas (101/102/103…), que decide quem vê a loja.
M-920 (15/12/2026): vale qualquer equipe de Cadastros › Venda › Equipe, e só elas.
M-977 (16/12/2026): a Equipe do USUÁRIO (era só organização) e o Duoke saíram da janela e do
banco; a da pessoa é só a das Equipes do bloco Contas (`sales_teams`).
"""
# ruff: noqa: S608
# SQL usa apenas nomes locais constantes e um schema temporário gerado por UUID.

import importlib.util
import json
from copy import deepcopy
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.deps.team_scope import resolve_team_scope
from app.models import Equipe, StoreInfo, User, UserRole
from app.schemas.pricing import StoreInfoCreate, StoreInfoPatch
from app.schemas.users import UserCreate, UserOut, UserPatch


def _equipe_recusada(resposta) -> None:
    assert resposta.status_code == 422, resposta.text
    assert resposta.json()["detail"] == {
        "code": "equipe_inexistente",
        "message": "Equipe não existe no cadastro.",
    }


@pytest.mark.parametrize(
    ("schema", "required"),
    [
        (StoreInfoCreate, {"platform": "shopee"}),
        (StoreInfoPatch, {}),
    ],
)
def test_commercial_team_accepts_only_positive_integer_or_null(schema, required):
    # M-920: se a equipe existe quem confere é a rota (o 4 e o 101 passam aqui).
    for value in (1, 2, 3, 4, 101, None):
        assert schema(**required, commercial_team=value).commercial_team == value
    for value in (-1, 0, True, False, 1.0, "1", "1.1"):
        with pytest.raises(ValidationError):
            schema(**required, commercial_team=value)


def test_commercial_team_patch_does_not_include_access_fields():
    schema = StoreInfoPatch
    assert schema(commercial_team=2).model_dump(exclude_unset=True) == {"commercial_team": 2}
    assert schema(commercial_team=None).model_dump(exclude_unset=True) == {"commercial_team": None}
    assert "commercial_team" not in schema().model_dump(exclude_unset=True)


@pytest.mark.parametrize(
    ("schema", "required"), [(UserCreate, {"email": "team@davinci-test.com"}), (UserPatch, {})]
)
def test_m977_usuario_sem_equipe_unica_nem_duoke(schema, required):
    """M-977: a aba antiga que ainda manda os dois campos não quebra: eles são ignorados."""
    corpo = schema(**required, commercial_team=2, duoke="fulano").model_dump(exclude_unset=True)
    assert "commercial_team" not in corpo and "duoke" not in corpo
    assert "commercial_team" not in schema.model_fields and "duoke" not in schema.model_fields
    assert not {"commercial_team", "duoke"} & set(UserOut.model_fields)
    assert not {"commercial_team", "duoke"} & {c.name for c in User.__table__.columns}


@pytest.mark.asyncio
async def test_patch_user_commercial_team_preserves_access(client, make_user, auth_as, db):
    """M-977: a Equipe única que a aba antiga mande não grava nada e não mexe no acesso."""
    admin = await make_user(role=UserRole.ADMIN)
    target = await make_user(
        permissions={
            "lojas_info": {"view": True, "edit": False, "delete": False},
            "tabela_precos_todas_contas": {"view": True, "edit": False, "delete": False},
        }
    )
    target.sales_teams = [101, 10001]
    target.stock_tags = ["sa"]
    target.marketing_teams = ["video"]
    visible = StoreInfo(user_id=admin.id, platform="ml", sales_team=101, commercial_team=1)
    hidden = StoreInfo(user_id=admin.id, platform="ml", sales_team=102, commercial_team=1)
    db.add_all([visible, hidden])
    await db.commit()
    old_permissions = deepcopy(target.permissions)
    auth_as(admin)

    for value in (2, None):
        response = await client.patch(
            f"/api/users/{target.id}", json={"commercial_team": value, "duoke": "x"}
        )
        assert response.status_code == 200, response.text
        assert "commercial_team" not in response.json() and "duoke" not in response.json()
        await db.refresh(target)
        assert target.sales_teams == [101, 10001]
        assert target.stock_tags == ["sa"]
        assert target.marketing_teams == ["video"]
        assert target.permissions == old_permissions
        scope = await resolve_team_scope(db, target)
        assert scope.unrestricted is False
        assert scope.store_info_ids == {visible.id}


@pytest.mark.asyncio
async def test_patch_store_equipe_troca_quem_ve_a_loja(client, make_user, auth_as, db):
    """A "Equipe" da tela de Lojas é a equipe de vendas: Equipe 2 → 102 (o
    vendedor de Londres deixa de ver, o de Israel passa a ver); "Sem equipe" →
    nenhuma; e gravar só o `sales_team` acerta o número."""
    admin = await make_user(role=UserRole.ADMIN)
    londres = await make_user()
    londres.sales_teams = [101]
    israel = await make_user()
    israel.sales_teams = [102]
    store = StoreInfo(user_id=admin.id, platform="shopee", sales_team=101, commercial_team=1)
    db.add(store)
    await db.commit()
    auth_as(admin)

    for value, sales, ve_londres, ve_israel in (
        (2, 102, set(), {store.id}),
        (None, None, set(), set()),
        (1, 101, {store.id}, set()),
        (3, 103, set(), set()),
    ):
        response = await client.patch(
            f"/api/pricing/store-info/{store.id}", json={"commercial_team": value}
        )
        assert response.status_code == 200, response.text
        assert response.json()["commercial_team"] == value
        assert response.json()["sales_team"] == sales
        await db.refresh(store)
        assert (store.commercial_team, store.sales_team) == (value, sales)
        assert (await resolve_team_scope(db, londres)).store_info_ids == ve_londres
        assert (await resolve_team_scope(db, israel)).store_info_ids == ve_israel

    response = await client.patch(
        f"/api/pricing/store-info/{store.id}", json={"sales_team": 102}
    )
    assert response.status_code == 200, response.text
    assert (response.json()["commercial_team"], response.json()["sales_team"]) == (2, 102)
    # M-920: equipe que não está no cadastro é recusada inteira (o outro campo também não grava).
    for corpo in ({"sales_team": 201}, {"commercial_team": 4}, {"commercial_team": 4, "cnpj": "9"}):
        response = await client.patch(f"/api/pricing/store-info/{store.id}", json=corpo)
        _equipe_recusada(response)
        await db.refresh(store)
        assert (store.commercial_team, store.sales_team, store.cnpj) == (2, 102, None)
    # Mexer em outro campo não mexe na equipe.
    response = await client.patch(
        f"/api/pricing/store-info/{store.id}", json={"cnpj": "1"}
    )
    assert (response.json()["commercial_team"], response.json()["sales_team"]) == (2, 102)
    # Com as duas, vale o número (o código do corpo é trocado pelo dele).
    response = await client.patch(
        f"/api/pricing/store-info/{store.id}", json={"commercial_team": 3, "sales_team": 201}
    )
    assert response.status_code == 200, response.text
    assert (response.json()["commercial_team"], response.json()["sales_team"]) == (3, 103)


@pytest.mark.asyncio
async def test_create_commercial_team_does_not_invent_access_codes(client, make_user, auth_as, db):
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    # M-977: a Equipe única da pessoa saiu; a que vier é ignorada e não vira código de acesso.
    response = await client.post(
        "/api/users",
        json={
            "email": "commercial-new@davinci-test.com",
            "name": "Time Novo",
            "commercial_team": 2,
        },
    )
    assert response.status_code == 201, response.text
    assert "commercial_team" not in response.json()
    assert response.json()["sales_teams"] is None
    user = await db.get(User, UUID(response.json()["id"]))
    assert user.sales_teams is None

    # Na LOJA a equipe é a de vendas: criar na Equipe 2 cria na 102 (Israel).
    response = await client.post(
        "/api/pricing/store-info", json={"platform": "shopee", "commercial_team": 2}
    )
    assert response.status_code == 201, response.text
    assert response.json()["commercial_team"] == 2
    assert response.json()["sales_team"] == 102
    store = await db.get(StoreInfo, UUID(response.json()["id"]))
    assert (store.commercial_team, store.sales_team) == (2, 102)
    response = await client.post(
        "/api/pricing/store-info", json={"platform": "shopee", "sales_team": 103}
    )
    assert (response.json()["commercial_team"], response.json()["sales_team"]) == (3, 103)
    response = await client.post("/api/pricing/store-info", json={"platform": "shopee"})
    assert (response.json()["commercial_team"], response.json()["sales_team"]) == (None, None)


@pytest.mark.asyncio
async def test_equipe_que_nao_existe_nao_entra_na_pessoa(client, make_user, auth_as, db):
    """M-920. Quem já tem um código solto (201, 10001) continua salvando; código novo que não é
    equipe ninguém ganha."""
    auth_as(await make_user(role=UserRole.ADMIN))
    alvo = await make_user()
    alvo.sales_teams, alvo.name = [101, 201], "Antes"
    await db.commit()
    rota = f"/api/users/{alvo.id}"
    for corpo in (
        {"sales_teams": [101, 104]},
        {"sales_teams": [102, 202]},
        {"sales_teams": [1]},
        {"sales_teams": [104], "name": "Depois", "status": "suspended"},
    ):
        _equipe_recusada(await client.patch(rota, json=corpo))
        await db.refresh(alvo)
        assert alvo.sales_teams == [101, 201]
        assert (alvo.name, alvo.status.value) == ("Antes", "active")

    for corpo, codigos in (
        ({"sales_teams": [201, 102, 102]}, [102, 201]),
        ({"name": "Depois"}, [102, 201]),
        ({"sales_teams": [103]}, [103]),
        ({"sales_teams": []}, None),
    ):
        r = await client.patch(rota, json=corpo)
        assert r.status_code == 200, r.text
        assert r.json()["sales_teams"] == codigos
    # O 201 saiu: agora é código novo, e não volta.
    _equipe_recusada(await client.patch(rota, json={"sales_teams": [201]}))


@pytest.mark.asyncio
async def test_criar_com_equipe_que_nao_existe_nao_grava_nada(client, make_user, auth_as, db):
    auth_as(await make_user(role=UserRole.ADMIN))
    email = f"equipe-{uuid4().hex[:8]}@davinci-test.com"
    for corpo in ({"sales_teams": [101, 201]}, {"sales_teams": [4]}):
        _equipe_recusada(await client.post("/api/users", json={"email": email, "name": email[:13], **corpo}))
    assert await db.scalar(select(User.id).where(User.email == email)) is None
    for corpo in ({"commercial_team": 4}, {"sales_team": 201}, {"sales_team": 1}):
        r = await client.post("/api/pricing/store-info", json={"platform": "shopee", **corpo})
        _equipe_recusada(r)
    assert (await db.scalars(select(StoreInfo.id))).all() == []

    r = await client.post(
        "/api/users",
        json={"email": email, "name": email[:13], "sales_teams": [103, 101]},
    )
    assert r.status_code == 201, r.text
    assert r.json()["sales_teams"] == [101, 103]


@pytest.mark.asyncio
async def test_equipe_nova_do_cadastro_vale_na_conta_e_na_pessoa(client, make_user, auth_as, db):
    """M-921: sem o CHECK (1, 2, 3), a equipe 4 cadastrada grava pela rota e pelo banco, e decide
    quem vê a conta como as outras."""
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    db.add(Equipe(id=104, numero=4, nome="Norte"))
    pessoa = await make_user()
    pessoa.sales_teams = [101]
    conta = StoreInfo(user_id=admin.id, platform="shopee", sales_team=101, commercial_team=1)
    db.add(conta)
    await db.commit()

    r = await client.patch(f"/api/pricing/store-info/{conta.id}", json={"commercial_team": 4})
    assert r.status_code == 200, r.text
    assert (r.json()["commercial_team"], r.json()["sales_team"]) == (4, 104)
    assert (await resolve_team_scope(db, pessoa)).store_info_ids == set()
    r = await client.patch(f"/api/users/{pessoa.id}", json={"sales_teams": [104]})
    assert r.status_code == 200, r.text
    assert r.json()["sales_teams"] == [104]
    await db.refresh(pessoa)
    assert (await resolve_team_scope(db, pessoa)).store_info_ids == {conta.id}
    r = await client.post("/api/pricing/store-info", json={"platform": "ml", "sales_team": 104})
    assert r.status_code == 201, r.text
    assert (r.json()["commercial_team"], r.json()["sales_team"]) == (4, 104)
    # E a lista devolve o 4 (o teto do número também saiu da resposta).
    r = await client.get("/api/pricing/store-info")
    assert r.status_code == 200, r.text
    assert 4 in {x["commercial_team"] for x in r.json()}

    db.add(StoreInfo(user_id=admin.id, platform="ml", sales_team=104, commercial_team=4))
    await db.commit()


@pytest.mark.asyncio
async def test_migration_preserves_legacy_data_and_can_drop_only_new_columns(db):
    path = Path(__file__).resolve().parents[1] / "alembic/versions/0263_commercial_team.py"
    spec = importlib.util.spec_from_file_location("commercial_team_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    schema = f"commercial_team_test_{uuid4().hex}"
    migration.SCHEMA = schema

    def run_migration(sync_session, direction):
        migration.op = Operations(MigrationContext.configure(sync_session.connection()))
        getattr(migration, direction)()

    # Tiny temporary tables keep migration coverage independent of the app's
    # evolving schema. All DDL runs in the disposable test database.
    await db.execute(text(f"CREATE SCHEMA {schema}"))
    try:
        await db.execute(text(
            f"CREATE TABLE {schema}.users (id integer PRIMARY KEY, sales_teams jsonb, "
            "permissions jsonb, stock_tags jsonb)"
        ))
        await db.execute(text(
            f"CREATE TABLE {schema}.store_info (id integer PRIMARY KEY, sales_team integer)"
        ))
        cases = [
            (1, [101, 102], 1),
            (2, [201, 10001], 2),
            (3, [101, 201], None),
            (4, None, None),
            (5, [], None),
            (6, [10001], None),
            (7, [100, 200, 300], None),
            (8, [199], 1),
            (9, [299], 2),
        ]
        for user_id, access, _ in cases:
            await db.execute(text(
                f"INSERT INTO {schema}.users VALUES "
                "(:id, CAST(:access AS jsonb), CAST(:permissions AS jsonb), '[\"sa\"]'::jsonb)"
            ), {
                "id": user_id,
                "access": json.dumps(access) if access is not None else None,
                "permissions": json.dumps({"lojas_info": {"view": True}}),
            })
        await db.execute(text(
            f"INSERT INTO {schema}.store_info VALUES (1, 101), (2, 201), (3, 10001), (4, NULL)"
        ))

        async def snapshot(table):
            result = await db.execute(text(f"SELECT * FROM {schema}.{table} ORDER BY id"))
            return [dict(row) for row in result.mappings()]

        original_users = await snapshot("users")
        original_stores = await snapshot("store_info")
        await db.run_sync(run_migration, "upgrade")
        upgraded_users = await snapshot("users")
        assert [row.pop("commercial_team") for row in upgraded_users] == [c[2] for c in cases]
        assert upgraded_users == original_users
        upgraded_stores = await snapshot("store_info")
        assert [row.pop("commercial_team") for row in upgraded_stores] == [1, 1, 1, None]
        assert upgraded_stores == original_stores

        for table in ("users", "store_info"):
            with pytest.raises(IntegrityError):
                async with db.begin_nested():
                    await db.execute(text(
                        f"UPDATE {schema}.{table} SET commercial_team = 3 WHERE id = 1"
                    ))

        await db.run_sync(run_migration, "downgrade")
        assert await snapshot("users") == original_users
        assert await snapshot("store_info") == original_stores
    finally:
        await db.execute(text(f"DROP SCHEMA {schema} CASCADE"))
