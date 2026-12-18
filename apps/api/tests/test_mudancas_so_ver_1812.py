"""Sistema › Mudanças só para VER (18/12/2026, Eduardo: "em mudanças libere para o usuario harry
conseguir ver tbm").

A caixinha "Mudanças" (Ver, `sistema_mudancas`) do cadastro abre a lista e o detalhe da tela, sem
aprovar. Trava:
  • administrador sem a caixinha (e sem ser aprovador): 404 em tudo, como antes; o /me sem nada;
  • administrador com a caixinha: vê a lista e o detalhe (pode_aprovar/pode_cancelar falsos) e leva
    o mesmo 404 em Aprovar, Recusar, Cancelar e no resto; o /me com `mudancas_ver`, sem `mudancas`;
  • o aprovador continua igual (e ganha também `mudancas_ver`);
  • quem não é administrador ganha pelo grupo, como as outras caixinhas;
  • a caixinha do administrador só o aprovador muda (PUT /api/sistema-mudancas/quem-ve/{id}); nem o
    próprio administrador se dá a tela pelas caixinhas antigas (PATCH /permissions) nem ela nasce
    marcada ao criar ou salvar alguém;
  • o aviso de "pronta" segue só para os aprovadores.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import SistemaMudanca, SistemaMudancaAprovador, User, UserRole, UserStatus
from app.schemas.permissions import RESOURCES, Permissions
from app.services import acesso_grupos
from app.services import sistema_mudancas as svc

pytestmark = pytest.mark.asyncio

TOKEN = "robo-teste-1812"  # noqa: S105 — token falso de teste
ROBO = "mac-teste"
DIFF = "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n"
VER = {"view": True, "edit": False, "delete": False}
NADA = {"view": False, "edit": False, "delete": False}
TUDO = {"view": True, "edit": True, "delete": True}
# O JSON antigo do administrador que pede as mudanças: as 14 chaves de antes, todas marcadas.
ANTIGAS = {
    k: dict(TUDO)
    for k in (
        "anuncios",
        "auditoria",
        "cadastro",
        "conciliacao_frete",
        "devolucoes",
        "empresa",
        "margem",
        "permissoes",
        "produtos",
        "reembolso",
        "sincronizacoes",
        "tabela_precos",
        "tabela_precos_contas",
        "tabela_precos_produtos",
    )
}


@pytest.fixture
def avisos(monkeypatch):
    lista: list[dict] = []

    async def _emit(session, **kw):
        lista.append(kw)
        return None

    monkeypatch.setattr(svc, "emit_alert", _emit)
    return lista


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(get_settings(), "mudancas_agent_token", TOKEN)
    return {"X-Mudancas-Token": TOKEN}


async def _gente(db: AsyncSession, make_user, *, harry_permissoes: dict | None = None):
    harry = await make_user(
        role=UserRole.ADMIN,
        email="harry@davinci-test.com",
        permissions=dict(ANTIGAS if harry_permissoes is None else harry_permissoes),
    )
    harry.name = "harry potter"
    eduardo = await make_user(role=UserRole.ADMIN, email="heisenberg@davinci-test.com")
    eduardo.name = "heisenberg"
    joana = await make_user(role=UserRole.ADMIN, email="joana@davinci-test.com")
    comum = await make_user(email="comum@davinci-test.com")
    db.add(SistemaMudancaAprovador(user_id=eduardo.id))
    await db.commit()
    return harry, eduardo, joana, comum


async def _pedido(db: AsyncSession, dono: User, *, status: str = "pronta") -> SistemaMudanca:
    m = await svc.criar_pedido(
        db, dono=dono, titulo="Trocar texto do botão", descricao="Diz X; deve dizer Y.", onde="NF"
    )
    await db.flush()
    m.status = status
    m.diff = DIFF
    m.diff_sha = svc.sha_do_diff(DIFF)
    m.resumo = "Troquei o texto."
    await db.commit()
    return m


async def _relida(db: AsyncSession, u: User) -> User:
    await db.refresh(u)  # o que a API gravou (outra sessão)
    return u


async def _dar_caixinha(db: AsyncSession, u: User, ver: bool = True) -> None:
    await db.refresh(u)
    perms = dict(u.permissions or {})
    perms[svc.CHAVE_VER] = dict(VER if ver else NADA)
    await db.execute(update(User).where(User.id == u.id).values(permissions=perms))
    await db.commit()
    await db.refresh(u)


async def _tudo_404(client: AsyncClient, m: SistemaMudanca, *, ate_a_lista: bool) -> None:
    """O que muda alguma coisa (e, sem a caixinha, também a lista e o detalhe) responde 404."""
    if ate_a_lista:
        assert (await client.get("/api/sistema-mudancas")).status_code == 404
        assert (await client.get(f"/api/sistema-mudancas/{m.id}")).status_code == 404
    for acao, corpo in (
        ("aprovar", {"diff_sha": m.diff_sha}),
        ("recusar", {"motivo": "não quero"}),
        ("cancelar", {"motivo": "não quero"}),
    ):
        r = await client.post(f"/api/sistema-mudancas/{m.id}/{acao}", json=corpo)
        assert r.status_code == 404, acao
    for metodo in ("POST", "PUT", "PATCH", "DELETE"):
        assert (await client.request(metodo, f"/api/sistema-mudancas/{m.id}")).status_code == 404
        assert (await client.request(metodo, "/api/sistema-mudancas")).status_code == 404
    r = await client.get("/api/sistema-mudancas/qualquer/coisa")
    assert r.status_code == 404
    alvo = f"/api/sistema-mudancas/quem-ve/{m.pedido_por}"
    assert (await client.get(alvo)).status_code == 404
    assert (await client.put(alvo, json={"ver": True})).status_code == 404


# ── quem vê ───────────────────────────────────────────────────────────────


async def test_a_caixinha_existe_so_com_o_ver_e_nasce_desmarcada():
    assert svc.CHAVE_VER == "sistema_mudancas" and svc.CHAVE_VER in RESOURCES
    assert svc.CHAVE_VER in acesso_grupos.TELAS
    assert Permissions.from_jsonb({}).to_jsonb()[svc.CHAVE_VER] == NADA
    # O JSON antigo todo marcado (as chaves que ainda são tela) não traz a caixinha.
    validas = {k: v for k, v in ANTIGAS.items() if k in RESOURCES}
    assert Permissions.from_jsonb(validas).to_jsonb()[svc.CHAVE_VER] == NADA


async def test_admin_sem_caixinha_404_em_tudo(client: AsyncClient, db, make_user, auth_as):
    harry, _eduardo, joana, comum = await _gente(db, make_user)
    m = await _pedido(db, harry)
    for quem in (harry, joana, comum):
        auth_as(quem)
        await _tudo_404(client, m, ate_a_lista=True)
        me = (await client.get("/api/auth/me")).json()
        assert "mudancas" not in me and "mudancas_ver" not in me
    await db.refresh(m)
    assert m.status == "pronta"


async def test_admin_com_caixinha_ve_lista_e_detalhe_e_404_no_aprovar(
    client: AsyncClient, db, make_user, auth_as
):
    harry, _eduardo, joana, _comum = await _gente(db, make_user)
    pronta = await _pedido(db, harry)
    aprovada = await _pedido(db, harry, status="aprovada")
    await _dar_caixinha(db, harry)
    harry = await _relida(db, harry)
    auth_as(harry)

    me = (await client.get("/api/auth/me")).json()
    assert me["mudancas_ver"] is True and "mudancas" not in me

    r = await client.get("/api/sistema-mudancas", params={"status": "abertas"})
    assert r.status_code == 200, r.text
    assert {i["codigo"] for i in r.json()["itens"]} == {svc.codigo(pronta), svc.codigo(aprovada)}
    assert "robo_parado" in r.json()
    d = (await client.get(f"/api/sistema-mudancas/{pronta.id}")).json()
    assert d["diff"] == DIFF and d["resumo"] == "Troquei o texto." and d["status"] == "pronta"
    assert d["pode_aprovar"] is False and d["pode_cancelar"] is False
    d = (await client.get(f"/api/sistema-mudancas/{aprovada.id}")).json()
    assert d["pode_aprovar"] is False and d["pode_cancelar"] is False

    await _tudo_404(client, pronta, ate_a_lista=False)
    await _tudo_404(client, aprovada, ate_a_lista=False)
    for m, status_ in ((pronta, "pronta"), (aprovada, "aprovada")):
        await db.refresh(m)
        assert (m.status, m.aprovado_por, m.recusado_por) == (status_, None, None)

    # A caixinha de outra pessoa não vale para ele; desmarcada, volta o 404.
    auth_as(joana)
    await _tudo_404(client, pronta, ate_a_lista=True)
    await _dar_caixinha(db, harry, ver=False)
    auth_as(await _relida(db, harry))
    await _tudo_404(client, pronta, ate_a_lista=True)


async def test_so_o_ver_vale_e_quem_esta_suspenso_nao_ve(
    client: AsyncClient, db, make_user, auth_as
):
    harry, _eduardo, _joana, _comum = await _gente(db, make_user)
    m = await _pedido(db, harry)
    for caixinha in ({"view": False, "edit": True, "delete": True}, True, "sim", None, {"view": 1}):
        perms = {**ANTIGAS, svc.CHAVE_VER: caixinha}
        await db.execute(update(User).where(User.id == harry.id).values(permissions=perms))
        await db.commit()
        auth_as(await _relida(db, harry))
        assert svc.so_ve(harry) is False, caixinha
        assert (await client.get("/api/sistema-mudancas")).status_code == 404, caixinha
    await _dar_caixinha(db, harry)
    await db.execute(update(User).where(User.id == harry.id).values(status=UserStatus.SUSPENDED))
    await db.commit()
    auth_as(await _relida(db, harry))
    assert (await client.get(f"/api/sistema-mudancas/{m.id}")).status_code == 404


async def test_aprovador_continua_igual(client: AsyncClient, db, make_user, auth_as):
    harry, eduardo, _joana, _comum = await _gente(db, make_user)
    m = await _pedido(db, harry)
    auth_as(eduardo)
    me = (await client.get("/api/auth/me")).json()
    assert me["mudancas"] is True and me["mudancas_ver"] is True
    d = (await client.get(f"/api/sistema-mudancas/{m.id}")).json()
    assert d["pode_aprovar"] is True
    r = await client.post(f"/api/sistema-mudancas/{m.id}/aprovar", json={"diff_sha": d["diff_sha"]})
    assert r.status_code == 200 and r.json()["status"] == "aprovada"
    assert r.json()["pode_cancelar"] is True


async def test_usuario_de_grupo_com_a_caixinha_ve(client: AsyncClient, db, make_user, auth_as):
    harry, eduardo, joana, comum = await _gente(db, make_user)
    m = await _pedido(db, harry)
    # Qualquer administrador marca a caixinha no grupo, como as outras (aqui, a joana).
    auth_as(joana)
    r = await client.post(
        "/api/acesso/grupos",
        json={"nome": "Olha mudanças", "permissoes": {svc.CHAVE_VER: TUDO, "chamados": VER}},
    )
    assert r.status_code == 201, r.text
    grupo = r.json()
    assert grupo["permissoes"][svc.CHAVE_VER] == TUDO  # a cascata de sempre; só o Ver é lido
    r = await client.put(f"/api/users/{comum.id}/grupos", json={"grupo_ids": [grupo["id"]]})
    assert r.status_code == 200, r.text
    assert {"tela": svc.CHAVE_VER, "acao": "view"} in r.json()["ganha"]

    auth_as(await _relida(db, comum))
    me = (await client.get("/api/auth/me")).json()
    assert me["mudancas_ver"] is True and "mudancas" not in me
    assert (await client.get("/api/sistema-mudancas")).status_code == 200
    d = (await client.get(f"/api/sistema-mudancas/{m.id}")).json()
    assert d["pode_aprovar"] is False
    await _tudo_404(client, m, ate_a_lista=False)

    # Desmarcada no grupo, a pessoa perde na hora.
    auth_as(eduardo)
    r = await client.patch(
        f"/api/acesso/grupos/{grupo['id']}", json={"permissoes": {"chamados": VER}}
    )
    assert r.status_code == 200, r.text
    auth_as(await _relida(db, comum))
    await _tudo_404(client, m, ate_a_lista=True)
    assert "mudancas_ver" not in (await client.get("/api/auth/me")).json()


# ── a caixinha do administrador: só o aprovador muda ──────────────────────


async def test_caixinha_do_admin_so_o_aprovador_muda(client: AsyncClient, db, make_user, auth_as):
    harry, eduardo, joana, comum = await _gente(db, make_user)
    url = f"/api/sistema-mudancas/quem-ve/{harry.id}"

    # Nem ele mesmo, nem outro administrador: a rota nem existe para eles.
    for quem in (harry, joana, comum):
        auth_as(quem)
        assert (await client.get(url)).status_code == 404
        assert (await client.put(url, json={"ver": True})).status_code == 404
        assert (await client.put(url, content=b"lixo")).status_code == 404
    assert svc.CHAVE_VER not in (await _relida(db, harry)).permissions

    auth_as(eduardo)
    r = await client.get(url)
    assert r.json() == {"ver": False, "aprova": False, "administrador": True}
    r = await client.put(url, json={"ver": True})
    assert r.status_code == 200, r.text
    assert r.json() == {"ver": True, "aprova": False, "administrador": True}
    gravado = (await _relida(db, harry)).permissions
    assert gravado[svc.CHAVE_VER] == VER
    assert {k: v for k, v in gravado.items() if k != svc.CHAVE_VER} == ANTIGAS  # o resto fica
    eu = (await client.get(f"/api/sistema-mudancas/quem-ve/{eduardo.id}")).json()
    assert eu == {"ver": False, "aprova": True, "administrador": True}

    for corpo, codigo, status_ in (
        ({"ver": "sim"}, "ver_invalido", 422),
        ({}, "ver_invalido", 422),
    ):
        r = await client.put(url, json=corpo)
        assert (r.status_code, r.json()["detail"]["code"]) == (status_, codigo)
    r = await client.put(f"/api/sistema-mudancas/quem-ve/{comum.id}", json={"ver": True})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "pelo_grupo")
    assert svc.CHAVE_VER not in (await _relida(db, comum)).permissions
    for ruim in ("nao-e-uuid", "00000000-0000-0000-0000-000000000000"):
        assert (await client.get(f"/api/sistema-mudancas/quem-ve/{ruim}")).status_code == 404
        r = await client.put(f"/api/sistema-mudancas/quem-ve/{ruim}", json={"ver": True})
        assert r.status_code == 404

    # Marcada, ele vê; desmarcada pelo aprovador, volta o 404.
    m = await _pedido(db, harry)
    auth_as(await _relida(db, harry))
    assert (await client.get(f"/api/sistema-mudancas/{m.id}")).status_code == 200
    auth_as(eduardo)
    assert (await client.put(url, json={"ver": False})).json()["ver"] is False
    assert (await _relida(db, harry)).permissions[svc.CHAVE_VER] == NADA
    auth_as(await _relida(db, harry))
    assert (await client.get(f"/api/sistema-mudancas/{m.id}")).status_code == 404


async def test_salvar_ou_criar_alguem_nao_marca_a_caixinha(
    client: AsyncClient, db, make_user, auth_as
):
    harry, eduardo, joana, comum = await _gente(db, make_user)

    # Salvar a janela do administrador (o JSON antigo dele é todo marcado): a caixinha não vem.
    for quem in (eduardo, harry):
        auth_as(quem)
        r = await client.patch(
            f"/api/users/{harry.id}",
            json={
                "name": "harry potter",
                "status": "active",
                "stock_tags": [],
                "marketing_teams": [],
            },
        )
        assert r.status_code == 200, r.text
        assert svc.CHAVE_VER not in (await _relida(db, harry)).permissions

    # As caixinhas antigas (PATCH /permissions, que só o próprio administrador usa nele mesmo) não
    # dão a tela: a caixinha fica como estava, desmarcada ou marcada.
    auth_as(harry)
    tudo = {r: dict(TUDO) for r in RESOURCES}
    r = await client.patch(f"/api/users/{harry.id}/permissions", json={"permissions": tudo})
    assert r.status_code == 200, r.text
    gravado = (await _relida(db, harry)).permissions
    assert gravado[svc.CHAVE_VER] == NADA and gravado["margem"] == TUDO
    assert (await client.get("/api/sistema-mudancas")).status_code == 404
    await _dar_caixinha(db, harry)
    auth_as(await _relida(db, harry))
    sem = {r: dict(NADA) for r in RESOURCES}
    r = await client.patch(f"/api/users/{harry.id}/permissions", json={"permissions": sem})
    assert r.status_code == 200
    assert (await _relida(db, harry)).permissions[svc.CHAVE_VER] == VER

    # Nem para quem não é administrador e está fora dos grupos, nem ao criar alguém.
    auth_as(joana)
    r = await client.patch(
        f"/api/users/{comum.id}/permissions", json={"permissions": {svc.CHAVE_VER: VER}}
    )
    assert r.status_code == 200
    assert (await _relida(db, comum)).permissions[svc.CHAVE_VER] == NADA
    r = await client.post(
        "/api/users",
        json={"name": "pessoa nova 1812", "permissions": {svc.CHAVE_VER: VER, "chamados": VER}},
    )
    assert r.status_code == 201, r.text
    nova = r.json()
    assert nova["permissions"][svc.CHAVE_VER] == NADA and nova["permissions"]["chamados"] == VER


# ── avisos ────────────────────────────────────────────────────────────────


async def test_aviso_de_pronta_so_para_os_aprovadores(
    client: AsyncClient, db, make_user, auth_as, avisos, token
):
    harry, eduardo, _joana, _comum = await _gente(db, make_user)
    await _dar_caixinha(db, harry)
    m = await svc.criar_pedido(db, dono=harry, titulo="Outro", descricao="Faça Y.", onde=None)
    await db.commit()
    r = await client.post("/api/sistema-mudancas-robo/pegar", json={"robo": ROBO}, headers=token)
    assert r.json()["trabalho"]["id"] == str(m.id)
    r = await client.post(
        f"/api/sistema-mudancas-robo/{m.id}/resultado",
        json={
            "robo": ROBO,
            "status": "pronta",
            "resumo": "feito",
            "testes": "1 passed",
            "diff": DIFF,
            "branch": f"mudanca/M-{m.numero}",
            "commit": "c" * 40,
        },
        headers=token,
    )
    assert r.status_code == 200, r.text
    assert [a["user_id"] for a in avisos] == [eduardo.id]
    assert [u.id for u in await svc.aprovadores(db)] == [eduardo.id]
