"""DaVinci ERP: o Caddy só abre /erp para quem está liberado (thorfinn e heisenberg, por ora)."""

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import get_settings
from app.deps.auth import require_active_user
from app.models.enums import UserRole
from app.routers import erp_gate
from app.services import erp_acesso


def _client(role, email="liberado@exemplo.com"):
    app = FastAPI()
    app.include_router(erp_gate.router)
    user = SimpleNamespace(id="u1", email=email, role=role, is_active=True)
    app.dependency_overrides[require_active_user] = lambda: user
    return TestClient(app)


def _lista(monkeypatch, erp="", uranyx=""):
    settings = get_settings()
    monkeypatch.setattr(settings, "erp_usuarios", erp)
    monkeypatch.setattr(settings, "app_uranyx_usuarios", uranyx)


def test_liberado_entra_e_o_erp_recebe_quem_e(monkeypatch):
    _lista(monkeypatch, erp="Liberado@Exemplo.com")
    response = _client(UserRole.ADMIN).get("/api/erp-gate/authorize")
    assert response.status_code == 204
    assert response.headers["X-ERP-Actor"] == "liberado@exemplo.com"
    assert response.headers["X-ERP-Role"] == "admin"


def test_admin_fora_da_lista_e_quem_nao_e_admin_nao_entram(monkeypatch):
    _lista(monkeypatch, erp="liberado@exemplo.com")
    assert (
        _client(UserRole.ADMIN, "outro@exemplo.com").get("/api/erp-gate/authorize").status_code
        == 403
    )
    response = _client(UserRole.USER).get("/api/erp-gate/authorize")
    assert response.status_code == 403 and "X-ERP-Actor" not in response.headers


def test_sem_lista_do_erp_vale_a_do_app_uranyx_e_sem_nenhuma_ninguem_entra(monkeypatch):
    _lista(monkeypatch, uranyx="liberado@exemplo.com")
    assert erp_acesso.liberado(SimpleNamespace(role=UserRole.ADMIN, email="liberado@exemplo.com"))
    _lista(monkeypatch)
    assert _client(UserRole.ADMIN).get("/api/erp-gate/authorize").status_code == 403


def test_liberado_pelo_id_entra_fora_das_listas_e_so_sendo_admin(monkeypatch):
    _lista(monkeypatch)
    harry = "439ac041-2a38-4457-a2e4-61bf79ca8533"
    assert erp_acesso.liberado(
        SimpleNamespace(id=harry, role=UserRole.ADMIN, email="h@exemplo.com")
    )
    assert not erp_acesso.liberado(
        SimpleNamespace(id=harry, role=UserRole.USER, email="h@exemplo.com")
    )
    joana = "cea25322-c4e5-4b82-b8e3-56029cc948e4"  # 25/11/2026, Produtos 2 e Pedidos 2
    assert erp_acesso.liberado(
        SimpleNamespace(id=joana, role=UserRole.ADMIN, email="j@exemplo.com")
    )
    assert not erp_acesso.liberado(SimpleNamespace(id="u1", role=UserRole.ADMIN, email="x@y.com"))


# M-258: o segundo nível (só a aba Movimentação) para quem não é administrador, tem Controle de
# Estoque "ver" e ao menos uma tag de estoque válida. Fechado enquanto a chave única
# (estoque_movimentacao.SO_ADMINISTRADOR) estiver ligada.
def _operador(**kw):
    base = {
        "id": "op1",
        "email": "operador@exemplo.com",
        "role": UserRole.USER,
        "status": "active",
        "permissions": {"controle_estoque": {"view": True, "edit": True}},
        "stock_tags": ["pi"],
    }
    base.update(kw)
    return SimpleNamespace(**base)


def _cliente(user):
    app = FastAPI()
    app.include_router(erp_gate.router)
    app.dependency_overrides[require_active_user] = lambda: user
    return TestClient(app)


def test_m258_chave_ligada_ninguem_entra_pela_tag(monkeypatch):
    from app.services import estoque_movimentacao

    _lista(monkeypatch, erp="liberado@exemplo.com")
    monkeypatch.setattr(estoque_movimentacao, "SO_ADMINISTRADOR", True)
    assert not erp_acesso.so_movimentacao(_operador())
    # 10/12/2026 (migração Controle de Estoque → Pedidos): a chave fecha só a Movimentação; o
    # operador entra pela tela do Pedidos de consulta (a rota da Movimentação tem a própria trava).
    assert erp_acesso.ve_pedidos(_operador()) and erp_acesso.nivel(_operador()) == "movimentacao"
    assert _cliente(_operador()).get("/api/erp-gate/authorize-tela").status_code == 204
    assert _cliente(_operador()).get("/api/erp-gate/authorize").status_code == 403
    sem_tag = _operador(stock_tags=[])
    assert erp_acesso.nivel(sem_tag) is None
    assert _cliente(sem_tag).get("/api/erp-gate/authorize-tela").status_code == 403
    # O liberado continua igual nos dois portões.
    admin = SimpleNamespace(id="a1", email="liberado@exemplo.com", role=UserRole.ADMIN)
    r = _cliente(admin).get("/api/erp-gate/authorize-tela")
    assert (r.status_code, r.headers["X-ERP-Role"]) == (204, "admin")


def test_m258_chave_desligada_operador_com_tag_entra_so_na_tela(monkeypatch):
    from app.services import estoque_movimentacao

    _lista(monkeypatch, erp="liberado@exemplo.com")
    monkeypatch.setattr(estoque_movimentacao, "SO_ADMINISTRADOR", False)
    op = _operador()
    assert erp_acesso.nivel(op) == "movimentacao" and not erp_acesso.liberado(op)
    r = _cliente(op).get("/api/erp-gate/authorize-tela")
    assert r.status_code == 204
    assert r.headers["X-ERP-Role"] == "movimentacao"
    assert r.headers["X-ERP-Actor"] == "operador@exemplo.com"
    # Os dados do ERP (/api/erp-local/*) continuam só para o liberado.
    assert _cliente(op).get("/api/erp-gate/authorize").status_code == 403


def test_m258_quem_fica_de_fora_mesmo_com_a_chave_desligada(monkeypatch):
    from app.services import estoque_movimentacao

    _lista(monkeypatch, erp="liberado@exemplo.com")
    monkeypatch.setattr(estoque_movimentacao, "SO_ADMINISTRADOR", False)
    fora = [
        _operador(stock_tags=[]),  # sem tag
        _operador(stock_tags=[" ", None]),  # nada que seja tag
        _operador(permissions={}),  # sem Controle de Estoque
        _operador(permissions={"controle_estoque": {"view": False, "edit": True}}),
        _operador(status="suspended"),
        _operador(status="pending"),
        # Administrador fora da lista do ERP não entra pela tag (nível dele é o completo ou nada).
        _operador(role=UserRole.ADMIN),
    ]
    for u in fora:
        assert erp_acesso.nivel(u) is None, u
        assert _cliente(u).get("/api/erp-gate/authorize-tela").status_code == 403, u
    # Tag em maiúscula vale (as tags do cadastro são comparadas em minúscula).
    assert erp_acesso.nivel(_operador(stock_tags=["PI"])) == "movimentacao"
    # M-949: a tag nova do cadastro Tag de envio vale sozinha (a que não é de lá, o cadastro da
    # pessoa recusa).
    assert erp_acesso.nivel(_operador(stock_tags=["xx"])) == "movimentacao"


# 05/12/2026: a aba Produtos do Estoque só para consultar (Permissões › estoque_produtos).
def test_estoque_produtos_abre_so_a_tela(monkeypatch):
    _lista(monkeypatch, erp="liberado@exemplo.com")
    so_produtos = {"estoque_produtos": {"view": True}}
    op = _operador(permissions=so_produtos)
    assert erp_acesso.ve_produtos(op) and not erp_acesso.so_movimentacao(op)
    assert _cliente(op).get("/api/erp-gate/authorize-tela").status_code == 204
    assert _cliente(op).get("/api/erp-gate/authorize").status_code == 403
    for fora in (
        _operador(),  # sem a permissão nova: só a Movimentação, como hoje
        _operador(permissions=so_produtos, stock_tags=[]),
        _operador(permissions=so_produtos, status="suspended"),
        _operador(permissions={"estoque_produtos": {"view": False, "edit": True}}),
        _operador(permissions=so_produtos, role=UserRole.ADMIN),
    ):
        assert not erp_acesso.ve_produtos(fora), fora
