"""M-1015 (17/12/2026; dono: "quando desmarco a flag manutenção, desmarca de pedidos. corrigir.").

A linha Pedidos › Manutenção da janela do grupo tem a chave dela (`pedidos_manutencao`), separada da
linha Pedidos (`erp_pedidos`). Aqui: a regra (services/erp_acesso.ve_manutencao, manda_do_estoque e
nivel), o /me (`erp_manutencao`), o cadastro dos grupos (as duas chaves gravam e somam separadas) e
a migração 0687 (quem tem `erp_pedidos` ganha `pedidos_manutencao` com os mesmos Ver, Editar e
Excluir; descer tira a chave). A lista da rota, com a cerca: tests/test_pedido_manutencao.py
(test_quem_so_consulta_le_so_a_cerca_e_nao_grava); o botão do Estoque:
tests/test_manutencao_do_estoque_grupo_1712.py.
"""

# ruff: noqa: S608

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select, text

from app.config import get_settings
from app.models import AcessoGrupo, AcessoGrupoMembro, User, UserRole, UserStatus
from app.models.base import Base
from app.schemas.permissions import RESOURCES, Permissions
from app.security.jwt import issue_session_token
from app.services import acesso_grupos, erp_acesso

_RAIZ = Path(__file__).resolve().parent.parent
V = {"view": True, "edit": False, "delete": False}
VE = {"view": True, "edit": True, "delete": False}
VEX = {"view": True, "edit": True, "delete": True}
NADA = {"view": False, "edit": False, "delete": False}
PRODUTOS = {"estoque_produtos": V}


def _user(permissions, *, role=UserRole.USER, status=UserStatus.ACTIVE, tags=("pi",)):
    return SimpleNamespace(
        id="u-1",
        email="u@davinci-test.com",
        role=role,
        status=status,
        permissions=permissions,
        stock_tags=list(tags) if tags is not None else None,
    )


# ================================================================ a regra


def test_a_chave_nova_e_tela_de_grupo():
    assert "pedidos_manutencao" in RESOURCES
    assert "pedidos_manutencao" in acesso_grupos.TELAS
    # O GET /api/users/me/permissions aceita a pessoa com a chave gravada.
    assert Permissions.from_jsonb({"pedidos_manutencao": VE}).to_jsonb()["pedidos_manutencao"] == VE


@pytest.mark.parametrize(
    ("permissions", "tags", "ve"),
    [
        ({"pedidos_manutencao": V}, ("pi",), True),
        # Sem a Pedidos: a Manutenção vale sozinha.
        ({"pedidos_manutencao": VEX, "erp_pedidos": NADA}, ("cd",), True),
        # Só a Pedidos (com tudo): sem a Manutenção.
        ({"erp_pedidos": VEX}, ("pi",), False),
        # A cerca de sempre: sem tag de estoque, nada; o gerente de etiquetas, sim.
        ({"pedidos_manutencao": V}, (), False),
        ({"pedidos_manutencao": V, "controle_estoque_pedidos_todas_tags": True}, (), True),
        # O Ver é que abre; formato torto não vale.
        ({"pedidos_manutencao": {"view": False, "edit": True}}, ("pi",), False),
        ({"pedidos_manutencao": "true"}, ("pi",), False),
        ({"pedidos_manutencao": True}, ("pi",), False),
        # O operador de estoque sem a caixinha continua sem a Manutenção.
        ({"controle_estoque": V}, ("pi",), False),
    ],
)
def test_ve_manutencao(permissions, tags, ve):
    u = _user(permissions, tags=tags)
    assert erp_acesso.ve_manutencao(u) is ve
    assert erp_acesso.nivel(u) == ("movimentacao" if ve or erp_acesso.ve_pedidos(u) else None)


def test_so_a_manutencao_abre_o_erp_e_nao_a_pedidos():
    u = _user({"pedidos_manutencao": V})
    assert erp_acesso.nivel(u) == "movimentacao"
    assert erp_acesso.ve_pedidos(u) is False
    assert erp_acesso.ve_manutencao(u) is True


def test_administrador_e_suspenso_nao_passam_pela_caixinha():
    assert (
        erp_acesso.ve_manutencao(_user({"pedidos_manutencao": VEX}, role=UserRole.ADMIN)) is False
    )
    suspenso = _user({"pedidos_manutencao": VEX}, status=UserStatus.SUSPENDED)
    assert erp_acesso.ve_manutencao(suspenso) is False
    assert erp_acesso.nivel(suspenso) is None


@pytest.mark.parametrize(
    ("permissions", "manda"),
    [
        ({**PRODUTOS, "pedidos_manutencao": VE}, True),
        ({**PRODUTOS, "pedidos_manutencao": {"view": True, "edit": False, "delete": True}}, True),
        ({**PRODUTOS, "pedidos_manutencao": V}, False),
        # Até a M-1015 o botão vinha da Pedidos: com ela inteira e a Manutenção desmarcada, não vem.
        ({**PRODUTOS, "erp_pedidos": VEX}, False),
        ({**PRODUTOS, "erp_pedidos": VEX, "pedidos_manutencao": VE}, True),
        ({"pedidos_manutencao": VE}, False),  # sem a aba Produtos
    ],
)
def test_manda_do_estoque_pela_linha_manutencao(permissions, manda):
    assert erp_acesso.manda_do_estoque(_user(permissions)) is manda


# ================================================================ o /me


async def test_o_me_separa_a_manutencao_da_pedidos(client, db, make_user):
    casos = [
        # permissões, erp_manutencao, erp_pedidos, erp_manutencao_do_estoque
        ({"pedidos_manutencao": V}, True, False, False),
        ({"pedidos_manutencao": VE, **PRODUTOS}, True, False, True),
        ({"erp_pedidos": VEX, **PRODUTOS}, False, True, False),
        ({"erp_pedidos": VEX, "pedidos_manutencao": VEX, **PRODUTOS}, True, True, True),
        ({}, False, False, False),
    ]
    for permissions, manutencao, pedidos, do_estoque in casos:
        u = await make_user(role=UserRole.USER, permissions=permissions)
        u.stock_tags = ["pi"]
        await db.commit()
        token, _, _ = issue_session_token(sub=u.open_id, role=u.role.value)
        r = await client.get("/api/auth/me", cookies={get_settings().cookie_name: token})
        assert r.status_code == 200, r.text
        me = r.json()
        assert me["erp_manutencao"] is manutencao, permissions
        assert me["erp_pedidos"] is pedidos, permissions
        assert me["erp_manutencao_do_estoque"] is do_estoque, permissions


# ================================================================ o cadastro dos grupos


def test_no_grupo_as_duas_linhas_gravam_e_somam_separadas():
    # Desmarcar a Manutenção mantém a Pedidos, e o contrário.
    so_pedidos = acesso_grupos.limpar({"erp_pedidos": VEX, "pedidos_manutencao": NADA})
    assert so_pedidos == {"erp_pedidos": VEX}
    so_manutencao = acesso_grupos.limpar({"erp_pedidos": NADA, "pedidos_manutencao": VE})
    assert so_manutencao == {"pedidos_manutencao": VE}
    assert acesso_grupos.desconhecidas({"pedidos_manutencao": V}) == []
    soma = acesso_grupos.soma([so_pedidos, so_manutencao])
    assert (soma["erp_pedidos"], soma["pedidos_manutencao"]) == (VEX, VE)
    diferenca = acesso_grupos.diferenca(soma, acesso_grupos.soma([so_pedidos]))
    assert diferenca["perde"] == [
        {"tela": "pedidos_manutencao", "acao": "view"},
        {"tela": "pedidos_manutencao", "acao": "edit"},
    ]


async def test_desmarcar_no_grupo_muda_so_a_linha_e_a_pessoa_ve_o_que_ficou(
    client, db, make_user, auth_as
):
    """O PATCH do grupo (a janela do grupo) grava cada linha com o que veio, e a pessoa do grupo
    fica com o que o grupo marcou: o /me e a rota seguem a caixinha."""
    await _limpar_grupos(db)
    try:
        g = AcessoGrupo(
            nome="Vendas 1015",
            descricao="",
            permissoes={"erp_pedidos": VEX, "pedidos_manutencao": VEX},
        )
        db.add(g)
        await db.commit()
        pessoa = await make_user(
            permissions=acesso_grupos.calcular({}, [g.permissoes]) | {"estoque_produtos": V}
        )
        pessoa.stock_tags = ["pi"]
        db.add(AcessoGrupoMembro(grupo_id=g.id, user_id=pessoa.id))
        await db.commit()
        gid, pid = g.id, pessoa.id
        auth_as(await make_user(role=UserRole.ADMIN))

        async def marcar(permissoes):
            r = await client.patch(f"/api/acesso/grupos/{gid}", json={"permissoes": permissoes})
            assert r.status_code == 200, r.text
            db.expire_all()
            return (await db.get(AcessoGrupo, gid)).permissoes, (await db.get(User, pid))

        # Desmarca a Manutenção: a Pedidos fica.
        grupo, u = await marcar({"erp_pedidos": VEX, "pedidos_manutencao": NADA})
        assert grupo == {"erp_pedidos": VEX}
        assert (u.permissions["erp_pedidos"], u.permissions["pedidos_manutencao"]) == (VEX, NADA)
        assert erp_acesso.ve_pedidos(u) and not erp_acesso.ve_manutencao(u)
        assert not erp_acesso.manda_do_estoque(u)
        # Desmarca a Pedidos e marca só o Ver da Manutenção: a Manutenção fica, sem o botão.
        grupo, u = await marcar({"pedidos_manutencao": V})
        assert grupo == {"pedidos_manutencao": V}
        assert (u.permissions["erp_pedidos"], u.permissions["pedidos_manutencao"]) == (NADA, V)
        assert erp_acesso.ve_manutencao(u) and not erp_acesso.ve_pedidos(u)
        assert erp_acesso.nivel(u) == "movimentacao"
        assert not erp_acesso.manda_do_estoque(u)
    finally:
        await _limpar_grupos(db)


# ================================================================ a migração 0687


@pytest.fixture
def migracao():
    spec = importlib.util.spec_from_file_location(
        "migration_0687", _RAIZ / "alembic/versions/0687_pedidos_manutencao.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = Base.metadata.schema
    return mod


async def _limpar_grupos(db):
    await db.rollback()
    await db.execute(text(f'DELETE FROM "{Base.metadata.schema}".acesso_grupos'))
    await db.commit()


async def _passo(db, mod, nome: str) -> None:
    def _rodar(conn):
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()
    db.expire_all()


# Os grupos de 17/12/2026 que têm a linha Pedidos (Vendas, Churchill, Cairo SA: Ver, Editar e
# Excluir), um sem ela (Estoque) e dois de teste: o que só lê a Pedidos e o que já tem uma
# Manutenção (que não pode perder nada).
GRUPOS = {
    1: ("Estoque", {"controle_estoque": VEX}),
    2: ("Vendas", {"erp_pedidos": VEX, "devolucoes": VE, "controle_estoque": VE}),
    6: ("Churchill", {"erp_pedidos": VEX, "chamados": VEX}),
    7: ("Cairo SA", {"erp_pedidos": VEX, "nf_faturador": VEX}),
    8: ("Só lê", {"erp_pedidos": V}),
    9: ("Já tinha", {"erp_pedidos": V, "pedidos_manutencao": {**NADA, "edit": True}}),
}


async def _cenario(db, make_user):
    for gid, (nome, permissoes) in GRUPOS.items():
        db.add(AcessoGrupo(id=gid, nome=nome, descricao="", permissoes=permissoes))
    await db.commit()
    pessoas = {}
    for nome, grupos in {
        "israel": [2],
        "churchill": [6],
        "cairo sa": [7],
        "azeroth": [1],
        "le": [8],
        "ja": [9],
        "le e vendas": [2, 8],
    }.items():
        u = await make_user(
            permissions=acesso_grupos.calcular(
                {"controle_estoque_pedidos_layout": True}, [GRUPOS[g][1] for g in grupos]
            )
        )
        u.name = nome
        for g in grupos:
            db.add(AcessoGrupoMembro(grupo_id=g, user_id=u.id))
        pessoas[nome] = u
    # Quem nunca entrou em grupo: a permissão antiga por pessoa; e uma gravada torta.
    antiga = await make_user(permissions={"erp_pedidos": V, "produtos": V})
    antiga.name = "antiga"
    torta = await make_user(permissions={"erp_pedidos": "true"})
    torta.name = "torta"
    sem = await make_user(permissions={"produtos": V})
    sem.name = "sem"
    admin = await make_user(role=UserRole.ADMIN)
    admin.name = "admin"
    await db.commit()


async def _retrato(db) -> dict:
    db.expire_all()
    grupos = (await db.execute(select(AcessoGrupo).order_by(AcessoGrupo.id))).scalars().all()
    pessoas = (await db.execute(select(User))).scalars().all()
    return {
        "grupos": {g.id: g.permissoes for g in grupos},
        "pessoas": {p.name: p.permissions for p in pessoas},
    }


async def test_a_migracao_copia_a_pedidos_e_desce_igual(db, make_user, migracao):
    await _limpar_grupos(db)
    try:
        await _cenario(db, make_user)
        antes = await _retrato(db)

        await _passo(db, migracao, "upgrade")
        depois = await _retrato(db)

        g = depois["grupos"]
        for gid in (2, 6, 7):  # Vendas, Churchill e Cairo SA: Ver, Editar e Excluir nas duas
            assert g[gid]["pedidos_manutencao"] == VEX == g[gid]["erp_pedidos"], gid
        assert "pedidos_manutencao" not in g[1]  # o Estoque não tinha a Pedidos
        assert g[8]["pedidos_manutencao"] == V
        # A que já existia fica com o que tinha MAIS o da Pedidos (a cascata liga o Ver).
        assert g[9]["pedidos_manutencao"] == VE
        p = depois["pessoas"]
        assert p["israel"]["pedidos_manutencao"] == VEX
        assert p["churchill"]["pedidos_manutencao"] == VEX
        assert p["cairo sa"]["pedidos_manutencao"] == VEX
        assert p["le"]["pedidos_manutencao"] == V
        assert p["le e vendas"]["pedidos_manutencao"] == VEX
        assert p["ja"]["pedidos_manutencao"] == VE
        assert p["antiga"]["pedidos_manutencao"] == V
        assert p["azeroth"]["pedidos_manutencao"] == NADA  # tinha a Pedidos desmarcada
        assert p["torta"]["pedidos_manutencao"] == NADA
        assert "pedidos_manutencao" not in p["sem"]
        assert "pedidos_manutencao" not in p["admin"]

        # Ninguém perde nada: só a chave nova mudou, e cada pessoa fica com a soma dos grupos dela.
        for tipo in ("grupos", "pessoas"):
            for k, perms in depois[tipo].items():

                def sem_a_nova(caixinhas):
                    return {c: v for c, v in caixinhas.items() if c != "pedidos_manutencao"}

                assert sem_a_nova(perms) == sem_a_nova(antes[tipo][k]), (tipo, k)
        membros = (await db.execute(select(AcessoGrupoMembro))).scalars().all()
        for nome in ("israel", "churchill", "cairo sa", "le", "ja", "le e vendas", "azeroth"):
            uid = next(u.id for u in (await db.execute(select(User))).scalars() if u.name == nome)
            dos_grupos = [depois["grupos"][m.grupo_id] for m in membros if m.user_id == uid]
            assert (
                p[nome]["pedidos_manutencao"]
                == (acesso_grupos.soma(dos_grupos)["pedidos_manutencao"])
            ), nome

        # Subir de novo não muda nada; descer tira a chave de todos. Antes da 0687 ninguém a tem (a
        # API recusa a tela que não conhece): aí descer volta exatamente ao de antes. Aqui o grupo 9
        # e a "ja" a tinham de propósito, e ficam sem ela.
        await _passo(db, migracao, "upgrade")
        assert await _retrato(db) == depois
        await _passo(db, migracao, "downgrade")
        sem_ela = {
            tipo: {
                k: {c: v for c, v in perms.items() if c != "pedidos_manutencao"}
                for k, perms in antes[tipo].items()
            }
            for tipo in antes
        }
        assert await _retrato(db) == sem_ela
        assert sem_ela["grupos"][9] != antes["grupos"][9]
        assert {k: v for k, v in sem_ela["grupos"].items() if k != 9} == {
            k: v for k, v in antes["grupos"].items() if k != 9
        }
    finally:
        await _limpar_grupos(db)


async def test_sem_ninguem_com_a_pedidos_sobe_e_desce(db, make_user, migracao):
    await _limpar_grupos(db)
    await make_user(permissions={"produtos": V})
    await _passo(db, migracao, "upgrade")
    await _passo(db, migracao, "downgrade")


def test_a_cadeia(migracao):
    assert migracao.down_revision == "0682_lives_mega_produtos"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
