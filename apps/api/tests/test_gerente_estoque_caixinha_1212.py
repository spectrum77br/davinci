"""Eduardo 12/12/2026 — o Gerente do Estoque segue a caixinha "Estoque — aba Gerente" do cadastro
de grupos (Cadastros › Usuários grupos).

O pedido (pelo celular, com vídeo do pessoal do estoque vendo as abas Gerente e Movimentação em
gestaoestoque.com/erp-produtos): "Em estoque é pro pessoal ver só movimentação. Eles estão vendo
outras coisas hoje ... É pra aparecer só movimentação em estoque pra eles." E a regra da casa: o
acesso vale pelo cadastro de grupos, nos dois sentidos.

Aqui, o lado do servidor (a tela do ERP é apps/api/erp_local_tests/gerente-m718.cjs e a da web,
apps/web/tests/gerentes-m718.cjs e cadastro-usuarios-grupos.cjs):
- a caixinha existe no catálogo dos grupos (`estoque_gerente`) e nasce desligada;
- o pessoal do estoque (Controle de Estoque "ver" + tag, o nível "movimentacao" do ERP) sem a
  caixinha: o /me abre só a Movimentação (sem o ERP inteiro e sem a caixinha) e as rotas do
  Gerente do Estoque dão 403;
- marcar e desmarcar a caixinha no grupo dele grava e tira o dado (o /me mostra) — pelas rotas que
  a tela dos grupos chama (POST e PATCH /api/acesso/grupos, PUT /api/users/{id}/grupos);
- a caixinha sozinha (sem abrir o Estoque) não vale na regra; o formato torto não vale;
- o administrador continua lendo como antes; a caixinha não tira ninguém do "operador puro" (o
  Atendimento continua fechado para ele).
M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. A caixinha não abre mais o Gerente do
Estoque: com ou sem ela, quem não é administrador leva o 403 {"code": "admin_only"} (de 12/12 até a
M-823, marcada liberava, 200; sem ela, o 403 {"resource": "estoque_gerente"}). Ela sai da tela do
cadastro de grupos; o servidor ainda aceita e guarda a chave (os dados gravados ficam), e a regra
(`ve_o_gerente_do_estoque`) só escolhe os administradores que recebem o aviso "Escreva a melhoria".
Só pessoas e grupos criados pelo próprio teste.
"""

# ruff: noqa: F811 - o fixture `cenario` importado de tests/test_precos_tarefas

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import select

from app.deps.auth import require_admin
from app.main import app
from app.models import User, UserRole
from app.models.enums import UserStatus
from app.schemas.permissions import RESOURCES
from app.services import acesso_grupos, erp_acesso, gerentes
from app.services.atendimento import acesso as atendimento_acesso
from tests.test_precos_tarefas import VER, _corpo, cenario  # noqa: F401

URL = "/api/acesso/grupos"
NADA = {"view": False, "edit": False, "delete": False}
# M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até 12/12, com o recurso
# `estoque_gerente`).
PROIBIDO = {"code": "admin_only"}


def test_a_caixinha_esta_no_catalogo_dos_grupos():
    assert "estoque_gerente" in RESOURCES
    assert "estoque_gerente" in acesso_grupos.TELAS
    assert gerentes.GERENTE_DO_ESTOQUE == "estoque_gerente"
    # Logo depois da aba Produtos do Estoque (as vizinhas no catálogo e na tela).
    assert RESOURCES.index("estoque_gerente") == RESOURCES.index("estoque_produtos") + 1
    # Desligada de fábrica: a soma de grupos que não a marcam deixa o Ver desligado.
    assert acesso_grupos.soma([{"controle_estoque": VER}])["estoque_gerente"] == NADA


def _user(*, role=UserRole.USER, tags=("pi",), **permissions) -> User:
    tag = uuid.uuid4().hex[:6]
    return User(
        open_id=f"email:gerente-estoque-{tag}@davinci-test.com",
        email=f"gerente-estoque-{tag}@davinci-test.com",
        name=f"estoque {tag}",
        role=role,
        status=UserStatus.ACTIVE,
        stock_tags=list(tags),
        permissions=permissions,
    )


def test_a_regra_do_servidor(monkeypatch):
    from app.config import get_settings

    estoque = _user(controle_estoque=VER)
    assert erp_acesso.nivel(estoque) == "movimentacao" and erp_acesso.so_movimentacao(estoque)
    assert not gerentes.ve_o_gerente_do_estoque(estoque)
    assert not gerentes.pode_ver(estoque, "estoque", "tarefas")
    assert not gerentes.pode_ver(estoque, "estoque", "resumo")
    com = _user(controle_estoque=VER, estoque_gerente=VER)
    assert gerentes.ve_o_gerente_do_estoque(com)
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. A regra ainda reconhece a
    # caixinha, mas ela não abre mais o Gerente (até 12/12 abria).
    for oque in ("tarefas", "resumo"):
        assert not gerentes.pode_ver(com, "estoque", oque)
        with pytest.raises(HTTPException) as e:
            gerentes.exigir(com, "estoque", oque)
        assert (e.value.status_code, e.value.detail) == (403, PROIBIDO)
    # Pela aba Produtos de consulta também.
    assert gerentes.ve_o_gerente_do_estoque(_user(estoque_produtos=VER, estoque_gerente=VER))
    assert not gerentes.ve_o_gerente_do_estoque(_user(estoque_produtos=VER))
    # A caixinha sem abrir o Estoque (sem tag, ou sem a Movimentação nem a Produtos): nada.
    assert not gerentes.ve_o_gerente_do_estoque(
        _user(tags=(), controle_estoque=VER, estoque_gerente=VER)
    )
    assert not gerentes.ve_o_gerente_do_estoque(_user(estoque_gerente=VER))
    # Só o Ver vale; formato torto (só por gravação direta no banco) não vale nem derruba.
    for torto in ([], "sim", True, 1, {"view": "true"}, {"edit": True}, None):
        u = _user(controle_estoque=VER, estoque_gerente=torto)
        assert not gerentes.ve_o_gerente_do_estoque(u), torto
    u = _user(controle_estoque=VER)
    u.permissions = ["estoque_gerente"]
    assert not gerentes.tem_a_caixinha_do_gerente(u)
    # O administrador: o liberado (o ERP inteiro) vê pela regra; qualquer administrador lê pela
    # API, como antes (pode_ver).
    admin = _user(role=UserRole.ADMIN, tags=())
    monkeypatch.setattr(get_settings(), "erp_usuarios", admin.email)
    assert gerentes.ve_o_gerente_do_estoque(admin)
    outro = _user(role=UserRole.ADMIN, tags=())
    assert not gerentes.ve_o_gerente_do_estoque(outro)
    assert gerentes.pode_ver(outro, "estoque", "tarefas")
    assert gerentes.pode_ver(admin, "estoque", "resumo")
    # A caixinha é mais uma do estoque: não abre o Atendimento a quem é só do estoque.
    assert atendimento_acesso.operador_de_estoque(com)
    assert not atendimento_acesso.pode_ver(com)
    # O aviso "Escreva a melhoria" de uma linha do Estoque usa a mesma regra, mas M-823 só entre
    # os administradores (precos_tarefas.administradores_que_veem): o liberado recebe, o de fora
    # do ERP não; quem não é administrador não recebe mais, com ou sem a caixinha (até 12/12 o
    # `com` recebia).
    ve = gerentes.ve_o_resumo_da_linha("estoque")
    assert ve(admin) and not ve(outro)
    assert gerentes.aviso_so_quem_ve("estoque")


class Cadastro:
    """O administrador na tela dos grupos e o que a pessoa do estoque recebe a cada clique."""

    def __init__(self, client: AsyncClient, db, auth_as, admin: User):
        self.client, self.db, self.auth_as, self.admin = client, db, auth_as, admin

    def administrador(self) -> None:
        self.auth_as(self.admin)
        app.dependency_overrides.pop(require_admin, None)  # a permissão de verdade

    async def relida(self, pessoa: User) -> User:
        return (
            await self.db.execute(
                select(User).where(User.id == pessoa.id).execution_options(populate_existing=True)
            )
        ).scalar_one()

    async def grupo(self, permissoes: dict) -> dict:
        r = await self.client.post(
            URL, json={"nome": f"Estoque {uuid.uuid4().hex[:8]}", "permissoes": permissoes}
        )
        assert r.status_code == 201, r.text
        return r.json()

    async def telas(self, grupo: dict, permissoes: dict) -> None:
        r = await self.client.patch(f"{URL}/{grupo['id']}", json={"permissoes": permissoes})
        assert r.status_code == 200, r.text

    async def por_no_grupo(self, pessoa: User, grupo: dict) -> None:
        r = await self.client.put(
            f"/api/users/{pessoa.id}/grupos", json={"grupo_ids": [grupo["id"]]}
        )
        assert r.status_code == 200, r.text

    async def como(self, pessoa: User) -> dict:
        """O /me e as três rotas do Gerente do Estoque, lidas pela pessoa."""
        self.auth_as(await self.relida(pessoa))
        try:
            me = await self.client.get("/api/auth/me")
            assert me.status_code == 200, me.text
            rotas = {}
            for caminho in (
                "/api/pricing/tarefas",
                "/api/pricing/tarefas/opcoes",
                "/api/pricing/resumo",
            ):
                r = await self.client.get(caminho, params={"area": "estoque", "dept": "celular"})
                rotas[caminho] = (
                    r.status_code,
                    r.json().get("detail") if r.status_code == 403 else None,
                )
            return {"me": me.json(), "rotas": rotas}
        finally:
            self.administrador()


def _fechado(lido: dict) -> bool:
    return all(v == (403, PROIBIDO) for v in lido["rotas"].values())


def _aberto(lido: dict) -> bool:
    return all(status == 200 for status, _ in lido["rotas"].values())


@pytest.mark.asyncio
async def test_marcar_e_desmarcar_a_caixinha_no_grupo(client, db, auth_as, cenario, make_user):
    c = cenario
    admin = await make_user(role=UserRole.ADMIN)
    cad = Cadastro(client, db, auth_as, admin)
    cad.administrador()
    # Uma tarefa do Estoque (o administrador inclui, como antes).
    auth_as(c["admin"])
    r = await client.post("/api/pricing/tarefas", json=_corpo(c, area="estoque"))
    assert r.status_code == 201, r.text
    cad.administrador()

    # O pessoal do estoque de hoje: o grupo com o Controle de Estoque (ver e editar) e a tag.
    pessoa = _user(tags=("pi",))
    db.add(pessoa)
    await db.commit()
    grupo = await cad.grupo({"controle_estoque": {"view": True, "edit": True}})
    await cad.por_no_grupo(pessoa, grupo)

    # Sem a caixinha: o /me abre só a Movimentação (nem o ERP inteiro, nem a Produtos, nem a
    # caixinha) e as rotas do Gerente do Estoque dão 403 com o nome da caixinha.
    lido = await cad.como(pessoa)
    me = lido["me"]
    assert (me["erp"], me["erp_movimentacao"], me["erp_produtos"]) == (False, True, False)
    assert me["permissions"]["estoque_gerente"] == NADA
    assert _fechado(lido), lido["rotas"]

    # Marcar a caixinha no grupo: o servidor aceita e guarda (o /me mostra o Ver marcado). M-823
    # (Eduardo 12/12/2026): o Gerente é só do administrador — as rotas continuam fechadas, com o
    # mesmo 403 (até 12/12 marcar liberava: 200). Incluir continua só do administrador.
    await cad.telas(
        grupo, {"controle_estoque": {"view": True, "edit": True}, "estoque_gerente": VER}
    )
    relido = (await client.get(URL)).json()
    gravado = next(g for g in relido["grupos"] if g["id"] == grupo["id"])
    assert gravado["permissoes"]["estoque_gerente"]["view"] is True
    lido = await cad.como(pessoa)
    assert lido["me"]["permissions"]["estoque_gerente"]["view"] is True
    assert (lido["me"]["erp"], lido["me"]["erp_movimentacao"]) == (False, True)
    assert _fechado(lido), lido["rotas"]
    auth_as(await cad.relida(pessoa))
    r = await client.post("/api/pricing/tarefas", json=_corpo(c, area="estoque"))
    assert r.status_code == 403
    cad.administrador()

    # Desmarcar: o dado sai do grupo e do /me (o cadastro manda nos dois sentidos); as rotas
    # continuam fechadas.
    await cad.telas(grupo, {"controle_estoque": {"view": True, "edit": True}})
    lido = await cad.como(pessoa)
    assert lido["me"]["permissions"]["estoque_gerente"] == NADA
    assert _fechado(lido), lido["rotas"]

    # Dois grupos: vale a soma (basta um marcar) no dado gravado; o Gerente, M-823, continua
    # fechado (até 12/12 abria).
    outro = await cad.grupo({"controle_estoque": VER, "estoque_gerente": VER})
    r = await client.put(
        f"/api/users/{pessoa.id}/grupos", json={"grupo_ids": [grupo["id"], outro["id"]]}
    )
    assert r.status_code == 200, r.text
    lido = await cad.como(pessoa)
    assert lido["me"]["permissions"]["estoque_gerente"]["view"] is True
    assert _fechado(lido), lido["rotas"]

    # O administrador lê como antes, sem caixinha nenhuma (as três rotas: 200).
    assert _aberto(await cad.como(c["admin"]))


@pytest.mark.asyncio
async def test_a_tela_dos_grupos_lista_a_caixinha(client, auth_as, make_user):
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    app.dependency_overrides.pop(require_admin, None)
    r = await client.get(URL)
    assert r.status_code == 200, r.text
    assert "estoque_gerente" in r.json()["telas"]
