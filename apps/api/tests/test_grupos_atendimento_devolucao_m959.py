"""M-959 (16/12/2026, Prévia 167, parte D1) — os grupos no servidor.

- Atendimento › Caixa, Métricas e Garantia abrem pelas chaves dos grupos, e o item Atendimento do
  menu (`atendimento` no /me) para quem vê ao menos uma. Administrador e o dono veem sempre; o
  operador de estoque, nunca.
- Pedidos › Devolução abre com a linha Devoluções dos grupos (`devolucoes` Ver).

Só dados inventados.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute

from app.config import get_settings
from app.main import app
from app.models import UserRole, UserStatus
from app.routers import atendimento as rota
from app.security.jwt import issue_session_token
from app.services import erp_acesso
from app.services.atendimento import acesso

VER = {"view": True, "edit": False, "delete": False}
TUDO = {"view": True, "edit": True, "delete": True}
OPERADOR = {"controle_estoque": TUDO}


def _user(permissions=None, *, role=UserRole.USER, status=UserStatus.ACTIVE, tags=None, **kw):
    return SimpleNamespace(
        role=role,
        status=status,
        permissions=permissions,
        stock_tags=tags,
        email=kw.get("email", "alguem@davinci-test.com"),
        open_id=kw.get("open_id", "email:alguem@davinci-test.com"),
    )


# ================================================================ Atendimento


@pytest.mark.parametrize(
    ("permissions", "esperado"),
    [
        (None, []),
        ({}, []),
        # Outra tela qualquer não abre mais o Atendimento.
        ({"margem": TUDO, "chamados": TUDO}, []),
        ({"atendimento_caixa": VER}, ["caixa", "garantia"]),
        ({"atendimento_metricas": VER}, ["metricas"]),
        ({"garantias": VER}, ["garantia"]),
        (
            {"atendimento_caixa": VER, "atendimento_metricas": VER},
            ["caixa", "garantia", "metricas"],
        ),
        # Caixinha desmarcada ou em formato torto não abre nada.
        ({"atendimento_caixa": {"view": False, "edit": True}}, []),
        ({"atendimento_caixa": True, "atendimento_metricas": ["view"]}, []),
    ],
)
def test_cada_subaba_abre_com_a_chave_dela(permissions, esperado):
    quem = _user(permissions)
    assert acesso.abas(quem) == esperado
    assert acesso.pode_ver(quem) is bool(esperado)
    # Responder é de quem vê a Caixa.
    assert acesso.pode_responder(quem) is ("caixa" in esperado)


TODAS = ["caixa", "garantia", "metricas"]


def test_administrador_e_o_dono_veem_sem_grupo(monkeypatch):
    monkeypatch.setattr(get_settings(), "owner_open_id", "email:dono@davinci-test.com")
    assert acesso.abas(_user(role=UserRole.ADMIN)) == TODAS
    assert acesso.abas(_user(role=UserRole.ADMIN, permissions=OPERADOR, tags=["ci"])) == TODAS
    # O dono, sem ser administrador e sem grupo.
    dono = _user({}, open_id="email:dono@davinci-test.com")
    assert acesso.abas(dono) == TODAS
    assert not acesso.pode_mexer(dono)  # vê; configurar continua da lista
    # Sem o dono configurado, ninguém passa por ele (nem quem tem o open_id vazio).
    monkeypatch.setattr(get_settings(), "owner_open_id", "")
    assert acesso.abas(_user({}, open_id="")) == []


@pytest.mark.parametrize("status", [UserStatus.PENDING, UserStatus.SUSPENDED])
def test_quem_nao_esta_ativo_nao_ve(monkeypatch, status):
    monkeypatch.setattr(get_settings(), "owner_open_id", "email:dono@davinci-test.com")
    tudo = {"atendimento_caixa": TUDO, "atendimento_metricas": TUDO, "garantias": TUDO}
    assert acesso.abas(_user(tudo, status=status)) == []
    assert acesso.abas(_user(role=UserRole.ADMIN, status=status)) == []
    assert acesso.abas(_user({}, status=status, open_id="email:dono@davinci-test.com")) == []


def test_o_operador_de_estoque_continua_de_fora_com_as_caixinhas_marcadas():
    marcadas = {**OPERADOR, "atendimento_caixa": VER, "atendimento_metricas": VER}
    operador = _user(marcadas, tags=["ci"])
    assert acesso.operador_de_estoque(operador)
    assert acesso.abas(operador) == []
    assert not acesso.pode_responder(operador)
    # Com mais uma tela ele deixa de ser operador, e a caixinha passa a valer.
    supervisor = _user({**marcadas, "chamados": VER}, tags=["ci"])
    assert acesso.abas(supervisor) == TODAS


def _pedido(metodo: str, molde: str) -> SimpleNamespace:
    return SimpleNamespace(method=metodo, scope={"route": SimpleNamespace(path=molde)})


async def test_a_trava_das_rotas_e_por_subaba(monkeypatch):
    monkeypatch.setattr(rota, "SO_ADMIN", True)
    monkeypatch.setattr(get_settings(), "atendimento_usuarios", "quem-mexe@davinci-test.com")
    caixa = _user({"atendimento_caixa": VER})
    metricas = _user({"atendimento_metricas": VER})
    garantia = _user({"garantias": VER})
    casos = [
        ("/api/atendimento/conversas", caixa, [metricas, garantia]),
        ("/api/atendimento/resumo", caixa, [metricas, garantia]),
        ("/api/atendimento/metricas", metricas, [caixa, garantia]),
        ("/api/atendimento/metricas/equipes", metricas, [caixa, garantia]),
    ]
    for molde, passa, barrados in casos:
        assert await rota._so_admin(_pedido("GET", molde), passa) is passa
        for quem in barrados:
            with pytest.raises(HTTPException) as e:
                await rota._so_admin(_pedido("GET", molde), quem)
            assert e.value.status_code == 403
            assert e.value.detail == {"code": "atendimento_restrito"}


def _dependencias(dep) -> set:
    achadas = {dep.call}
    for d in dep.dependencies:
        achadas |= _dependencias(d)
    return achadas


def test_toda_rota_do_atendimento_passa_pela_trava():
    """Quem confere a subaba é `_so_admin`: rota nova sem ela abriria a Caixa a quem só vê outra."""
    sem_trava = [
        r.path
        for r in app.routes
        if isinstance(r, APIRoute)
        and r.path.startswith("/api/atendimento/")
        and rota._so_admin not in _dependencias(r.dependant)
    ]
    assert sem_trava == SEM_A_TRAVA


# As que já nasceram sem a trava da Caixa (cada uma com a dela).
SEM_A_TRAVA: list[str] = []


# ================================================================ Pedidos › Devolução


@pytest.mark.parametrize(
    ("quem", "ve"),
    [
        (_user({"devolucoes": VER}), True),
        (_user({"devolucoes": TUDO}, tags=["dv"]), True),
        (_user({"devolucoes": {"view": False, "edit": True}}), False),
        (_user({"devolucoes": True}), False),
        (_user({"erp_pedidos": TUDO, "controle_estoque": TUDO}, tags=["pi"]), False),
        (_user({"devolucoes": VER}, status=UserStatus.SUSPENDED), False),
        (_user({}), False),
        (_user(None), False),
    ],
)
def test_quem_ve_a_devolucao(quem, ve):
    assert erp_acesso.ve_devolucao(quem) is ve


def test_so_devolucoes_abre_a_tela_sem_abrir_o_resto():
    quem = _user({"devolucoes": VER})
    assert erp_acesso.nivel(quem) == "movimentacao"  # a porta da tela, sem nenhum dado do ERP
    assert not erp_acesso.liberado(quem)
    assert not erp_acesso.ve_pedidos(quem)
    assert not erp_acesso.so_movimentacao(quem)
    assert not erp_acesso.ve_anuncios(quem)
    assert erp_acesso.nivel(_user({"chamados": TUDO})) is None


# ================================================================ /me e as portas


def _cookie(u) -> dict[str, str]:
    token, _, _ = issue_session_token(sub=u.open_id, role=u.role.value)
    return {get_settings().cookie_name: token}


async def _me(client, u) -> dict:
    r = await client.get("/api/auth/me", cookies=_cookie(u))
    assert r.status_code == 200, r.text
    return r.json()


async def test_o_me_diz_o_mesmo_que_as_travas(client, db, make_user):
    casos = [
        # permissões, tags, atendimento_abas, erp_devolucao, erp_pedidos
        ({}, None, [], False, False),
        ({"devolucoes": VER}, None, [], True, False),
        ({"atendimento_metricas": VER}, None, ["metricas"], False, False),
        ({**OPERADOR, "atendimento_caixa": VER}, ["ci"], [], False, True),
        (
            {**OPERADOR, "atendimento_caixa": VER, "atendimento_metricas": VER, "devolucoes": VER},
            ["dv"],
            TODAS,
            True,
            True,
        ),
    ]
    for permissions, tags, abas, devolucao, pedidos in casos:
        u = await make_user(role=UserRole.USER, permissions=permissions)
        u.stock_tags = tags
        await db.commit()
        me = await _me(client, u)
        assert me["atendimento_abas"] == abas, permissions
        assert me["atendimento"] is bool(abas), permissions
        assert me["atendimento_responde"] is ("caixa" in abas), permissions
        assert me["erp_devolucao"] is devolucao, permissions
        assert me["erp_pedidos"] is pedidos, permissions

    admin = await make_user(role=UserRole.ADMIN)
    me = await _me(client, admin)
    assert (me["atendimento"], me["atendimento_abas"]) == (True, TODAS)
    assert me["erp_devolucao"] is False  # quem abre o Pedidos inteiro não passa por aqui


async def test_quem_so_tem_devolucoes_entra_pela_porta_e_le_so_a_devolucao(
    client, make_user, auth_as
):
    auth_as(await make_user(role=UserRole.USER, permissions={"devolucoes": VER}))
    porta = await client.get("/api/erp-gate/authorize-tela")
    assert porta.status_code == 204 and porta.headers["X-ERP-Role"] == "movimentacao"
    assert (await client.get("/api/erp-gate/authorize")).status_code == 403
    r = await client.get("/api/pedidos-venda/devolucoes")
    assert r.status_code == 200 and r.json()["pode_financeiro"] is False
    for fora in ("/api/pedidos-venda/manutencao", "/api/pedidos-venda/cortes"):
        assert (await client.get(fora)).status_code == 403, fora
    r = await client.post("/api/pedidos-consulta/lista", json={})
    assert r.status_code == 403
    # A janela da devolução de um pedido continua do Pedidos inteiro.
    assert (await client.get("/api/pedidos-venda/300100/devolucao")).status_code == 403
