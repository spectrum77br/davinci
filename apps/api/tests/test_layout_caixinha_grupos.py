"""11/12/2026 — a caixinha "A pessoa usa o Layout nesta tabela" da tabela Pedidos, de ponta a ponta
pelo cadastro (Cadastros › Usuários › grupos).

O Eduardo marcou a caixinha no grupo do churchill e o Layout não apareceu: "tem que valer ali no
cadastro onde eu tentei; se eu cliquei ali eu libero para quem eu quiser". Os testes de
tests/test_pedidos_estoque_migracao.py gravam a permissão e as colunas à mão; estes passam pelas
rotas que a tela chama (POST e PATCH /api/acesso/grupos, PUT /api/users/{id}/grupos) e leem, a
cada clique, o que a pessoa passa a receber: o /me (o que a tela Pedidos desenha) e a lista (o que
o servidor entrega).

- marcada (o grupo nasce assim): o operador de estoque fica com o Layout, começa nas colunas de
  trabalho e lê todas as situações, dentro das tags dele;
- desmarcada: a trava inteira (as 17 colunas de trabalho, sem Layout, só Em aberto, Em digitação e
  Em andamento); marcada de novo, solta; o grupo que deixa de abrir a tela (o Ver), trava;
- dois grupos: vale o mais aberto, e só contam os que abrem a tela Pedidos;
- quem só está no grupo do Controle de Estoque não tem caixinha da Pedidos (nada a liberar);
- a chave por pessoa (erp_acesso.LAYOUT_LIBERADO: churchill, israel, londres, marrocos) não vence
  a caixinha: com Pedidos, o cadastro manda nos dois sentidos; sem Pedidos, a chave vale;
- permissão em formato torto (gravada direto no banco) não derruba o /me nem a lista.
Só pessoas e grupos criados pelo próprio teste (banco de teste; o ERP é o exemplo local).
"""

# ruff: noqa: F811 - fixtures importadas de tests/test_pedidos_consulta

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.deps.auth import require_admin
from app.main import app
from app.models import User, UserRole
from app.services import acesso_colunas, erp_acesso
from tests.test_pedidos_consulta import (  # noqa: F401
    MALAS,
    PI,
    ROTA,
    V2,
    erp,
    exemplo,
    numeros,
    pessoa_de,
)

URL = "/api/acesso/grupos"
VER = {"view": True, "edit": False, "delete": False}
TUDO = {"view": True, "edit": True, "delete": True}
NADA = {"view": False, "edit": False, "delete": False}
TODAS = list(acesso_colunas.POR_CHAVE["pedidos"].chaves)
TRABALHO = list(acesso_colunas.COLUNAS_DO_ESTOQUE)
# O que o /me manda em colunas.pedidos (services/acesso_colunas.da_pessoa).
LIBERADA = {"ocultas": [], "sem_layout": False, "padrao": TRABALHO}
TRAVADA = {
    "ocultas": [c for c in TODAS if c not in TRABALHO],
    "sem_layout": True,
    "situacoes": [6, 21, 15],
}
# O que a tela dos grupos manda ao desmarcar e ao marcar a caixinha (só `colunas`).
DESMARCADA = {"colunas": {"pedidos": {"ocultas": [], "sem_layout": True}}}
MARCADA = {"colunas": {}}
# Do exemplo do ERP, para quem tem as tags mala e pi: V2 (venda ainda sem pedido no sistema), o
# 311299 (.pi, Em aberto) e o 310854 (mala, Atendido). O armazém travado só lê o Em aberto.
TUDO_DA_TAG = [V2, PI, MALAS]
SO_AS_TRES = [PI]


class Cadastro:
    """O administrador na tela dos grupos, e o que cada pessoa recebe depois de cada clique."""

    def __init__(self, client, db, auth_as, admin):
        self.client, self.db, self.auth_as, self.admin = client, db, auth_as, admin

    def _administrador(self) -> None:
        self.auth_as(self.admin)
        app.dependency_overrides.pop(require_admin, None)  # a permissão de verdade

    async def relida(self, pessoa: User) -> User:
        return (
            await self.db.execute(
                select(User).where(User.id == pessoa.id).execution_options(populate_existing=True)
            )
        ).scalar_one()

    async def grupo(self, permissoes: dict, **extra) -> dict:
        corpo = {"nome": f"Grupo {uuid.uuid4().hex[:8]}", "permissoes": permissoes, **extra}
        r = await self.client.post(URL, json=corpo)
        assert r.status_code == 201, r.text
        return r.json()

    async def alterar(self, grupo: dict, corpo: dict, **params) -> dict:
        r = await self.client.patch(f"{URL}/{grupo['id']}", json=corpo, params=params)
        assert r.status_code == 200, r.text
        return r.json()

    async def por_nos_grupos(self, pessoa: User, *grupos: dict) -> None:
        r = await self.client.put(
            f"/api/users/{pessoa.id}/grupos", json={"grupo_ids": [g["id"] for g in grupos]}
        )
        assert r.status_code == 200, r.text

    async def me(self, pessoa: User) -> dict:
        self.auth_as(await self.relida(pessoa))
        r = await self.client.get("/api/auth/me")
        self._administrador()
        assert r.status_code == 200, r.text
        return r.json()

    async def lista(self, pessoa: User, corpo: dict | None = None) -> list[str]:
        self.auth_as(await self.relida(pessoa))
        r = await self.client.post(ROTA, json=corpo or {})
        self._administrador()
        return numeros(r)

    async def confere(self, pessoa: User, colunas: dict, pedidos: list[str]) -> None:
        """O /me e a lista da pessoa, e as duas regras do servidor que saem deles."""
        me = await self.me(pessoa)
        assert me["colunas"].get("pedidos") == colunas
        assert await self.lista(pessoa) == pedidos
        relida = await self.relida(pessoa)
        travada = "situacoes" in colunas
        assert erp_acesso.layout_liberado(relida) is not travada
        assert erp_acesso.situacoes_do_armazem(relida) == ((6, 21, 15) if travada else None)
        # A busca pelo número e o filtro da tela não furam a trava (o 310854 está Atendido).
        achados = await self.lista(pessoa, {"q": "310854"})
        assert achados == ([] if travada else [MALAS])


async def _cadastro(client, db, auth_as, make_user) -> Cadastro:
    admin = await make_user(role=UserRole.ADMIN)
    c = Cadastro(client, db, auth_as, admin)
    c._administrador()
    return c


async def test_marcar_desmarcar_marcar_de_novo_e_tirar_o_ver(
    client, db, erp, pessoa_de, auth_as, make_user
):
    c = await _cadastro(client, db, auth_as, make_user)
    churchill = await pessoa_de(role=UserRole.USER, permissions={}, stock_tags=["mala", "pi"])

    # 1) O grupo abre o Controle de Estoque e a tela Pedidos. A caixinha nasce marcada: nada de
    # colunas gravado, nem no grupo nem na pessoa, e nenhuma chave por pessoa.
    g = await c.grupo({"controle_estoque": TUDO, "erp_pedidos": VER})
    assert g["colunas"] == {}
    await c.por_nos_grupos(churchill, g)
    relida = await c.relida(churchill)
    assert relida.permissions["erp_pedidos"] == VER and relida.colunas_grupo is None
    assert erp_acesso.LAYOUT_LIBERADO not in relida.permissions
    await c.confere(churchill, LIBERADA, TUDO_DA_TAG)

    # 2) Desmarca a caixinha: a trava inteira, gravada no grupo e na pessoa na hora.
    assert (await c.alterar(g, DESMARCADA))["colunas"] == DESMARCADA["colunas"]
    assert (await c.relida(churchill)).colunas_grupo == DESMARCADA["colunas"]
    await c.confere(churchill, TRAVADA, SO_AS_TRES)

    # 3) Marca de novo: liberado de novo.
    assert (await c.alterar(g, MARCADA))["colunas"] == {}
    assert (await c.relida(churchill)).colunas_grupo is None
    await c.confere(churchill, LIBERADA, TUDO_DA_TAG)

    # 4) O grupo fecha colunas e deixa a caixinha: liberado, sem as fechadas (nem no começo).
    fecha = {"colunas": {"pedidos": {"ocultas": ["cliente", "total"], "sem_layout": False}}}
    await c.alterar(g, fecha)
    sem_as_duas = {
        "ocultas": ["cliente", "total"],
        "sem_layout": False,
        "padrao": [k for k in TRABALHO if k != "cliente"],
    }
    await c.confere(churchill, sem_as_duas, TUDO_DA_TAG)
    # ... e as mesmas colunas fechadas com a caixinha desmarcada: a trava somada a elas.
    fecha["colunas"]["pedidos"]["sem_layout"] = True
    await c.alterar(g, fecha)
    fechadas = {*TRAVADA["ocultas"], "cliente"}  # o Total a trava já fechava
    somada = {**TRAVADA, "ocultas": [k for k in TODAS if k in fechadas]}
    await c.confere(churchill, somada, SO_AS_TRES)
    await c.alterar(g, MARCADA)
    await c.confere(churchill, LIBERADA, TUDO_DA_TAG)

    # 5) O grupo deixa de abrir a tela Pedidos (o Ver desmarcado): a pessoa volta a ser só do
    # Controle de Estoque, travada. A conferência avisa antes de gravar.
    so_estoque = {"permissoes": {"controle_estoque": TUDO}}
    aviso = await c.alterar(g, so_estoque, so_conferir="true")
    assert [m["perde"] for m in aviso["mudancas"]] == [[{"tela": "erp_pedidos", "acao": "view"}]]
    await c.confere(churchill, LIBERADA, TUDO_DA_TAG)  # só conferir não grava
    await c.alterar(g, so_estoque)
    assert (await c.relida(churchill)).permissions["erp_pedidos"] == NADA
    await c.confere(churchill, TRAVADA, SO_AS_TRES)


async def test_dois_grupos_vale_o_mais_aberto(client, db, erp, pessoa_de, auth_as, make_user):
    c = await _cadastro(client, db, auth_as, make_user)
    a = await c.grupo({"controle_estoque": TUDO, "erp_pedidos": VER}, **DESMARCADA)
    b = await c.grupo({"erp_pedidos": VER})
    estoque = await c.grupo({"controle_estoque": TUDO})
    assert a["colunas"] == DESMARCADA["colunas"] and b["colunas"] == {}

    # A (tira o Layout) + B (deixa): liberado, mesmo com a caixinha de A desmarcada.
    dos_dois = await pessoa_de(role=UserRole.USER, permissions={}, stock_tags=["mala", "pi"])
    await c.por_nos_grupos(dos_dois, a, b)
    await c.confere(dos_dois, LIBERADA, TUDO_DA_TAG)
    # A (tira o Layout) + o do Controle de Estoque (não abre Pedidos, não conta): travado.
    de_a = await pessoa_de(role=UserRole.USER, permissions={}, stock_tags=["mala", "pi"])
    await c.por_nos_grupos(de_a, a, estoque)
    await c.confere(de_a, TRAVADA, SO_AS_TRES)

    # B também desmarca: agora TODOS os grupos que abrem a tela tiram o Layout -> trava.
    await c.alterar(b, DESMARCADA)
    await c.confere(dos_dois, TRAVADA, SO_AS_TRES)
    # A marca: as duas pessoas ficam liberadas (cada alteração recalcula todas as do grupo).
    await c.alterar(a, MARCADA)
    await c.confere(dos_dois, LIBERADA, TUDO_DA_TAG)
    await c.confere(de_a, LIBERADA, TUDO_DA_TAG)

    # Colunas: a coluna só some se todos os grupos que abrem a tela a fecham.
    await c.alterar(
        a, {"colunas": {"pedidos": {"ocultas": ["cliente", "sku"], "sem_layout": False}}}
    )
    await c.alterar(b, {"colunas": {"pedidos": {"ocultas": ["cliente"], "sem_layout": True}}})
    sem_cliente = {
        "ocultas": ["cliente"],
        "sem_layout": False,
        "padrao": [k for k in TRABALHO if k != "cliente"],
    }
    await c.confere(dos_dois, sem_cliente, TUDO_DA_TAG)


async def test_o_grupo_do_controle_de_estoque_e_um_grupo_com_pedidos(
    client, db, erp, pessoa_de, auth_as, make_user
):
    c = await _cadastro(client, db, auth_as, make_user)
    paris = await pessoa_de(role=UserRole.USER, permissions={}, stock_tags=["mala", "pi"])
    thatcher = await pessoa_de(role=UserRole.USER, permissions={}, stock_tags=["mala", "pi"])

    # O grupo "Estoque" (o pessoal dos armazéns): só o Controle de Estoque. A tabela Pedidos é da
    # tela erp_pedidos: pedida neste grupo, não fica gravada — não há caixinha a marcar aqui.
    estoque = await c.grupo({"controle_estoque": TUDO}, **DESMARCADA)
    assert estoque["colunas"] == {}
    marcada = {"colunas": {"pedidos": {"ocultas": [], "sem_layout": False}}}
    assert (await c.alterar(estoque, marcada))["colunas"] == {}
    tabelas = {t["chave"]: t["tela"] for t in (await client.get(URL)).json()["tabelas"]}
    assert tabelas["pedidos"] == "erp_pedidos"
    assert tabelas["estoque_movimentacao"] == "controle_estoque"
    await c.por_nos_grupos(paris, estoque)
    await c.por_nos_grupos(thatcher, estoque)
    await c.confere(paris, TRAVADA, SO_AS_TRES)

    # Para liberar UMA pessoa do Estoque: um grupo à parte que abre Pedidos (a caixinha marcada).
    layout = await c.grupo({"erp_pedidos": VER})
    await c.por_nos_grupos(paris, estoque, layout)
    await c.confere(paris, LIBERADA, TUDO_DA_TAG)
    await c.confere(thatcher, TRAVADA, SO_AS_TRES)  # a colega do mesmo armazém não muda
    # A caixinha desse grupo desmarcada: a trava volta; a pessoa fora dele, também.
    await c.alterar(layout, DESMARCADA)
    await c.confere(paris, TRAVADA, SO_AS_TRES)
    await c.alterar(layout, MARCADA)
    await c.confere(paris, LIBERADA, TUDO_DA_TAG)
    await c.por_nos_grupos(paris, estoque)
    assert (await c.relida(paris)).permissions["erp_pedidos"] == NADA
    await c.confere(paris, TRAVADA, SO_AS_TRES)

    # Ligar o Ver de Pedidos no próprio grupo Estoque: a caixinha nasce marcada, então o grupo
    # INTEIRO fica liberado de uma vez (a conferência avisa quem ganha a tela). Para manter a
    # trava, a caixinha tem de ser desmarcada junto.
    com_pedidos = {"permissoes": {"controle_estoque": TUDO, "erp_pedidos": VER}}
    aviso = await c.alterar(estoque, com_pedidos, so_conferir="true")
    assert len(aviso["mudancas"]) == 2
    assert all(m["ganha"] == [{"tela": "erp_pedidos", "acao": "view"}] for m in aviso["mudancas"])
    await c.alterar(estoque, com_pedidos)
    await c.confere(paris, LIBERADA, TUDO_DA_TAG)
    await c.confere(thatcher, LIBERADA, TUDO_DA_TAG)
    await c.alterar(estoque, DESMARCADA)
    await c.confere(paris, TRAVADA, SO_AS_TRES)
    await c.confere(thatcher, TRAVADA, SO_AS_TRES)


async def test_a_chave_por_pessoa_nao_vence_a_caixinha_desmarcada(
    client, db, erp, pessoa_de, auth_as, make_user
):
    # churchill, israel, londres e marrocos: a chave por pessoa ligada E o grupo que abre Pedidos.
    c = await _cadastro(client, db, auth_as, make_user)
    com_chave = {erp_acesso.LAYOUT_LIBERADO: True}
    israel = await pessoa_de(role=UserRole.USER, permissions=com_chave, stock_tags=["mala", "pi"])
    g = await c.grupo({"controle_estoque": TUDO, "erp_pedidos": VER})
    await c.por_nos_grupos(israel, g)
    # A soma dos grupos não apaga a chave; com a caixinha marcada, liberado como sempre.
    assert (await c.relida(israel)).permissions[erp_acesso.LAYOUT_LIBERADO] is True
    await c.confere(israel, LIBERADA, TUDO_DA_TAG)

    # A caixinha desmarcada: a trava inteira, mesmo com a chave (antes ficavam as 23 colunas e
    # todas as situações, só sem o botão).
    await c.alterar(g, DESMARCADA)
    assert (await c.relida(israel)).permissions[erp_acesso.LAYOUT_LIBERADO] is True
    await c.confere(israel, TRAVADA, SO_AS_TRES)
    await c.alterar(g, MARCADA)
    await c.confere(israel, LIBERADA, TUDO_DA_TAG)

    # Sem Pedidos (só o grupo do Controle de Estoque) não há caixinha: aí a chave vale.
    estoque = await c.grupo({"controle_estoque": TUDO})
    await c.por_nos_grupos(israel, estoque)
    relida = await c.relida(israel)
    assert relida.permissions["erp_pedidos"] == NADA
    assert relida.permissions[erp_acesso.LAYOUT_LIBERADO] is True
    await c.confere(israel, LIBERADA, TUDO_DA_TAG)
    # ... e quem não tem nem a chave nem Pedidos fica travado.
    paris = await pessoa_de(role=UserRole.USER, permissions={}, stock_tags=["mala", "pi"])
    await c.por_nos_grupos(paris, estoque)
    await c.confere(paris, TRAVADA, SO_AS_TRES)


async def test_permissao_em_formato_torto_nao_derruba_o_me_nem_a_lista(
    client, db, erp, pessoa_de, auth_as, make_user
):
    # Só acontece com gravação direta no banco (a tela e a soma dos grupos gravam sempre
    # {view, edit, delete}). No 4a8c00ad dava AttributeError no /me: a pessoa nem abria o sistema.
    c = await _cadastro(client, db, auth_as, make_user)
    g = await c.grupo({"controle_estoque": TUDO, "erp_pedidos": VER})
    for torta in (["view"], "view", True, 1):
        for chave in (False, True):
            permissoes = {"controle_estoque": TUDO, "erp_pedidos": torta}
            if chave:
                permissoes[erp_acesso.LAYOUT_LIBERADO] = True
            pessoa = await pessoa_de(
                role=UserRole.USER, permissions=permissoes, stock_tags=["mala", "pi"]
            )
            # Não é Pedidos: sem a chave, travado; com ela, liberado.
            if chave:
                await c.confere(pessoa, LIBERADA, TUDO_DA_TAG)
            else:
                await c.confere(pessoa, TRAVADA, SO_AS_TRES)
        # Pelo cadastro a permissão volta ao formato certo, e a caixinha passa a mandar.
        await c.por_nos_grupos(pessoa, g)
        assert (await c.relida(pessoa)).permissions["erp_pedidos"] == VER
        await c.confere(pessoa, LIBERADA, TUDO_DA_TAG)
