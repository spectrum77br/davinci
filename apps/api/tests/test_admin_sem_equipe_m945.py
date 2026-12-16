"""M-945 (15/12/2026): administrador não entra em equipe.

Eduardo: "Equipe 1 é do Londres. haisemberg é ADM Ele já visualiza todas as contas." A equipe do
administrador só servia para a Cobrança por equipe das Tarefas ir também para ele; o que ele vê
não depende dela. Pessoas FABRICADAS (nunca a produção).

M-977 (16/12/2026): a Equipe única da pessoa (`commercial_team`) saiu; a equipe é só a das Contas
(`sales_teams`). O teste da migration 0660 a põe de volta só durante ele.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.deps.team_scope import resolve_team_scope
from app.models import AuthCode, Base, StoreInfo, UserRole, UserStatus
from app.routers import auth as auth_router
from app.security.otp import hash_code
from app.services import bootstrap, precos_tarefas
from tests.colunas_antes_da_0676 import colunas_de_antes

_RAIZ = Path(__file__).resolve().parent.parent
DONO = "dono@davinci-test.com"


async def _pessoa(db, make_user, nome, *, papel=UserRole.USER, times=..., **mais):
    u = await make_user(role=papel, email=mais.pop("email", f"{nome}@davinci-test.com"))
    u.name = nome
    if times is not ...:  # sem isto fica SQL NULL; None gravaria JSON null, como a tela
        u.sales_teams = times
    for campo, valor in mais.items():
        setattr(u, campo, valor)
    await db.commit()
    return u


# ------------------------------------------------------------------ a janela Editar (PATCH)


async def test_patch_recusa_equipe_em_administrador_e_nada_muda(client, db, make_user, auth_as):
    dono = await make_user(role=UserRole.ADMIN)
    alvo = await _pessoa(db, make_user, "adm", papel=UserRole.ADMIN, times=[101])
    auth_as(dono)
    for corpo in (
        {"sales_teams": [101]},
        {"sales_teams": [201], "name": "outro"},
        {"commercial_team": None, "sales_teams": [102]},
    ):
        r = await client.patch(f"/api/users/{alvo.id}", json=corpo)
        assert r.status_code == 422, corpo
        assert r.json()["detail"] == {
            "code": "admin_sem_equipe",
            "mensagem": "Administrador vê todas as contas: não entra em equipe.",
        }
        await db.refresh(alvo)
        assert (alvo.name, alvo.sales_teams) == ("adm", [101])
    # M-977: a Equipe única saiu; a que a aba antiga mande é ignorada (não recusa, não grava).
    r = await client.patch(f"/api/users/{alvo.id}", json={"commercial_team": 2})
    assert r.status_code == 200, r.text
    await db.refresh(alvo)
    assert (alvo.name, alvo.sales_teams) == ("adm", [101])


async def test_patch_de_administrador_sem_mexer_na_equipe_ou_limpando_passa(
    client, db, make_user, auth_as
):
    dono = await make_user(role=UserRole.ADMIN)
    alvo = await _pessoa(
        db, make_user, "adm", papel=UserRole.ADMIN, times=[101], stock_tags=["sa"]
    )
    auth_as(dono)
    # Outro campo, sem falar de equipe: salva e a equipe de antes nem é olhada.
    r = await client.patch(f"/api/users/{alvo.id}", json={"name": "Adm Dois"})
    assert r.status_code == 200, r.text
    r = await client.patch(f"/api/users/{alvo.id}", json={"sales_teams": []})
    assert r.status_code == 200, r.text
    saida = r.json()
    assert (saida["name"], saida["sales_teams"]) == ("Adm Dois", None)
    assert saida["stock_tags"] == ["sa"]
    r = await client.patch(f"/api/users/{alvo.id}", json={"sales_teams": None})
    assert r.status_code == 200, r.text


async def test_patch_de_quem_nao_e_administrador_segue_igual(client, db, make_user, auth_as):
    dono = await make_user(role=UserRole.ADMIN)
    alvo = await _pessoa(db, make_user, "vendedor")
    auth_as(dono)
    r = await client.patch(f"/api/users/{alvo.id}", json={"sales_teams": [102]})
    assert r.status_code == 200, r.text
    assert r.json()["sales_teams"] == [102]


# ------------------------------------------------------------------ virar administrador


def _como_dono(monkeypatch):
    """O dono vem da configuração (OWNER_OPEN_ID): aqui, um e-mail inventado."""

    class _Config:
        def __init__(self, real):
            self._real = real
            self.owner_open_id = f"email:{DONO}"

        def __getattr__(self, nome):
            return getattr(self._real, nome)

    monkeypatch.setattr(auth_router, "_settings", _Config(auth_router._settings))
    monkeypatch.setattr(bootstrap, "get_settings", lambda: _Config(auth_router._settings))


async def test_dono_que_vira_administrador_no_login_sai_da_equipe(
    client, db, make_user, monkeypatch
):
    _como_dono(monkeypatch)
    dono = await _pessoa(db, make_user, "dono", times=[101], email=DONO)
    dono.status = UserStatus.PENDING
    outro = await _pessoa(db, make_user, "vendedor", times=[102])
    agora = datetime.now(UTC)
    for email in (DONO, outro.email):
        db.add(
            AuthCode(
                email=email,
                code_hash=hash_code("ABC123"),
                prefix="AB",
                session_nonce="nonce-de-teste",
                expires_at=agora + timedelta(minutes=5),
            )
        )
    await db.commit()
    for email in (DONO, outro.email):
        r = await client.post(
            "/api/auth/verify",
            json={"email": email, "code": "ABC123"},
            cookies={auth_router.NONCE_COOKIE: "nonce-de-teste"},
        )
        assert r.status_code == 200, r.text
    await db.refresh(dono)
    await db.refresh(outro)
    assert (dono.role, dono.status) == (UserRole.ADMIN, UserStatus.ACTIVE)
    assert dono.sales_teams is None
    # Quem entra e não vira administrador continua na equipe.
    assert (outro.role, outro.sales_teams) == (UserRole.USER, [102])


async def test_dono_que_vira_administrador_ao_subir_a_api_sai_da_equipe(db, make_user, monkeypatch):
    _como_dono(monkeypatch)
    dono = await _pessoa(db, make_user, "dono", times=[101], email=DONO)
    outro = await _pessoa(db, make_user, "vendedor", times=[102])
    await bootstrap.promote_owner_if_needed()
    await db.refresh(dono)
    await db.refresh(outro)
    assert dono.role == UserRole.ADMIN
    assert dono.sales_teams is None
    assert (outro.role, outro.sales_teams) == (UserRole.USER, [102])


# ------------------------------------------------------------------ a migration 0660


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0660", _RAIZ / "alembic/versions/0660_admin_sem_equipe.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = Base.metadata.schema
    return mod


async def _rodar(db, mod, passo: str) -> None:
    def _executar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    conn = await db.connection()
    await conn.run_sync(_executar)
    await db.commit()


async def _linhas(db) -> dict[str, dict]:
    """A linha inteira de cada pessoa, com o tipo do JSON e o xmin (muda só quando é gravada)."""
    r = await db.execute(
        text(
            "SELECT name, to_jsonb(u) - 'updated_at' AS tudo, jsonb_typeof(sales_teams) AS tipo,"
            f' xmin::text AS versao FROM "{Base.metadata.schema}".users u'
        )
    )
    return {x.name: {"tudo": x.tudo, "tipo": x.tipo, "versao": x.versao} for x in r}


async def test_migration_0660_tira_so_os_administradores_da_equipe(db, make_user, capsys):
    async with colunas_de_antes(db):
        await _a_0660(db, make_user, capsys)


async def _a_0660(db, make_user, capsys):
    mod = _carregar()
    assert mod.revision == "0660_admin_sem_equipe"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1

    adm = UserRole.ADMIN
    heis = await _pessoa(db, make_user, "heisenberg", papel=adm, times=[101])
    heis.threema = "ABCD1234"
    heis.stock_tags, heis.marketing_teams = ["sa"], ["video"]
    so_contas = await _pessoa(db, make_user, "so contas", papel=adm, times=[102, 201])
    so_contas.threema = None
    await _pessoa(db, make_user, "json null", papel=adm, times=None)
    await _pessoa(db, make_user, "lista vazia", papel=adm, times=[])
    await _pessoa(db, make_user, "sem nada", papel=adm)
    londres = await _pessoa(db, make_user, "londres", times=[101])
    londres.threema = "EFGH5678"
    await _pessoa(db, make_user, "israel", times=[102])
    await _pessoa(db, make_user, "armazem", stock_tags=["ra"])
    await _pessoa(db, make_user, "saiu", times=[101], status=UserStatus.SUSPENDED)
    # A Equipe única (a coluna que a 0676 tirou) só por SQL: o model não a conhece mais.
    for nome, equipe in (("heisenberg", 1), ("londres", 1), ("israel", 2), ("saiu", 1)):
        await db.execute(
            text(f'UPDATE "{Base.metadata.schema}".users SET commercial_team = :e WHERE name = :n'),
            {"e": equipe, "n": nome},
        )
    loja = StoreInfo(user_id=heis.id, platform="ml", sales_team=103, commercial_team=3)
    da_1 = StoreInfo(user_id=heis.id, platform="ml", sales_team=101, commercial_team=1)
    db.add_all([loja, da_1])
    await db.commit()
    id_da_1 = da_1.id

    async def _ve(pessoa):
        await db.refresh(pessoa)
        e = await resolve_team_scope(db, pessoa)
        return e.unrestricted, e.store_info_ids

    antes = await _linhas(db)
    via = [await _ve(heis), await _ve(so_contas), await _ve(londres)]
    cobra = precos_tarefas.usuarios_por_equipe(await precos_tarefas.usuarios_com_threema(db))
    assert [u.name for u in cobra[1]] == ["heisenberg", "londres"]
    await db.commit()

    await _rodar(db, mod, "upgrade")
    db.expire_all()
    depois = await _linhas(db)
    mudou = {n for n in antes if antes[n]["versao"] != depois[n]["versao"]}
    assert mudou == {"heisenberg", "so contas"}
    for nome in mudou:
        esperado = {**antes[nome]["tudo"], "commercial_team": None, "sales_teams": None}
        assert depois[nome]["tudo"] == esperado
        assert depois[nome]["tipo"] is None  # SQL NULL, e não JSON null
    saida = capsys.readouterr().out
    assert "[0660] heisenberg (administrador) saiu da equipe: tinha Equipe 1 e contas das" in saida
    assert "equipes [101]" in saida and "equipes [102, 201]" in saida
    assert "[0660] Equipe 1: londres\n" in saida  # sem o administrador e sem quem saiu
    assert "[0660] Equipe 2: israel\n" in saida and "[0660] Equipe 3: ninguém\n" in saida
    assert "@" not in saida  # nenhum e-mail no log do deploy

    # O que cada um vê não muda; a Cobrança da Equipe 1 fica só com o londres.
    assert via == [await _ve(heis), await _ve(so_contas), await _ve(londres)]
    assert via[0][0] is True and via[2] == (False, {id_da_1})
    pessoas = await precos_tarefas.usuarios_com_threema(db)
    cobra = precos_tarefas.usuarios_por_equipe(pessoas)
    assert {n: [u.name for u in lista] for n, lista in cobra.items()} == {1: ["londres"]}
    rodape = precos_tarefas.equipes_da_cobranca(pessoas)
    assert [(e.equipe, e.nomes) for e in rodape] == [(1, ["londres"])]
    # A Cobrança por usuário ainda pode escolher o administrador.
    assert "heisenberg" in {u.name for u in pessoas}
    await db.commit()

    # De novo: ninguém mais a mudar. A volta não mexe em nada.
    await _rodar(db, mod, "upgrade")
    assert "nenhum administrador estava em equipe" in capsys.readouterr().out
    await _rodar(db, mod, "downgrade")
    assert await _linhas(db) == depois
    assert "não volta" in capsys.readouterr().out


@pytest.mark.parametrize("papel", [UserRole.USER, UserRole.ADMIN])
async def test_o_que_a_pessoa_ve_so_depende_do_papel_e_dos_codigos(db, make_user, papel):
    """O antes e o depois de cada papel: o administrador vê tudo com e sem equipe; quem é de
    equipe vê as contas dela; quem não tem equipe nenhuma segue como hoje (vê tudo)."""
    dono = await make_user(role=UserRole.ADMIN)
    minha = StoreInfo(user_id=dono.id, platform="ml", sales_team=101, commercial_team=1)
    outra = StoreInfo(user_id=dono.id, platform="ml", sales_team=102, commercial_team=2)
    db.add_all([minha, outra])
    await db.commit()
    com = await _pessoa(db, make_user, "com", papel=papel, times=[101])
    sem = await _pessoa(db, make_user, "sem", papel=papel)
    e_com, e_sem = await resolve_team_scope(db, com), await resolve_team_scope(db, sem)
    assert e_sem.unrestricted is True
    if papel == UserRole.ADMIN:
        assert e_com.unrestricted is True
    else:
        assert (e_com.unrestricted, e_com.store_info_ids) == (False, {minha.id})
