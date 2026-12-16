"""M-959 (16/12/2026) — a migração 0670: Caixa e Métricas marcadas nos 6 grupos e a saída do grupo
"E-mail do atendimento", com os grupos como estavam na produção em 16/12/2026 (só as caixinhas).

Cobre: o que cada pessoa abria e o que passa a abrir (ninguém perde tela), as travas que param sem
mudar nada, o banco sem grupos, e descer igual.
"""

# ruff: noqa: S608

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select, text

from app.config import get_settings
from app.models import AcessoGrupo, AcessoGrupoMembro, User, UserRole, UserStatus
from app.models.base import Base
from app.services import acesso_colunas, acesso_grupos, erp_acesso
from app.services.atendimento import acesso

_RAIZ = Path(__file__).resolve().parent.parent
TRES = ["caixa", "garantia", "metricas"]


def _caixas(texto: str) -> dict[str, dict[str, bool]]:
    """ "chamados:ve devolucoes:vex" → a matriz do grupo."""
    nomes = (("v", "view"), ("e", "edit"), ("x", "delete"))
    return {
        tela: {acao: letra in letras for letra, acao in nomes}
        for tela, letras in (par.split(":") for par in texto.split())
    }


GRUPOS = {
    1: ("Estoque", "controle_estoque:vex"),
    2: (
        "Vendas",
        "anuncios:ve cadastro_produtos:v chamados:ve controle_estoque:ve devolucoes:ve"
        " erp_pedidos:vex estoque_produtos:ve faturamento:v logistica:ve lojas_info:ve"
        " marketing_lives:ve produtos:ve reembolso:ve tabela_precos:ve tabela_precos_contas:v"
        " tabela_precos_produtos:ve tabela_precos_tarefas:v",
    ),
    3: ("E-mail do atendimento", "atendimento_email:ve"),
    4: ("Estoque produtos", "estoque_produtos:v"),
    5: ("Chamados e devoluções", "chamados:ve devolucoes:vex"),
    6: (
        "Churchill",
        "cadastro_produtos:v chamados:vex controle_estoque:vex devolucoes:ve erp_pedidos:vex"
        " financeiro_suprimentos:v logistica:ve lojas_info:vex margem:ve tabela_precos:ve"
        " tabela_precos_tarefas:v",
    ),
    7: (
        "Cairo SA",
        "alertas:vex atendimento_sites:ve cadastro:vex cadastro_produtos:vex chamados:vex"
        " controle_estoque:vex devolucoes:ve email_padroes:vex emissao_servico:vex empresa:vex"
        " erp_pedidos:vex financeiro_suprimentos:v imobilizado:vex integracoes:vex logistica:ve"
        " lojas_info:vex marcas:vex marketing_criativos:ve nf_faturador:vex nf_faturamento:vex"
        " redes_sociais:vex segmentos:vex sincronizacoes:vex sync_logs:vex",
    ),
}
TODAS = ["cd", "ci", "dv", "pi", "ra", "sp"]
# pessoa → (grupos, tags de envio, o que abre do Atendimento, vê Pedidos › Devolução)
PESSOAS = {
    "azeroth": ([1], ["ra"], [], False),
    "coreia": ([1], ["sp"], [], False),
    "espanha": ([1], ["ci"], [], False),
    "factor": ([1], ["cd"], [], False),
    "paris": ([1], ["pi"], [], False),
    "israel": ([2, 3], TODAS, TRES, True),
    "londres": ([2], TODAS, TRES, True),
    "marrocos": ([2, 4], TODAS, TRES, True),
    "thatcher": ([1, 4, 5], ["dv"], TRES, True),
    "churchill": ([6], TODAS, TRES, True),
    "cairo sa": ([7], TODAS, TRES, True),
    "bill gates": ([], None, TRES, False),  # o dono, sem grupo
}
DONO = "email:dono-m959@davinci-test.com"


def _via_antes(u) -> bool:
    """Como era até a M-959: toda pessoa ativa, menos o operador de estoque."""
    return u.status == UserStatus.ACTIVE and not acesso.operador_de_estoque(u)


@pytest.fixture
def migracao():
    spec = importlib.util.spec_from_file_location(
        "migration_0670", _RAIZ / "alembic/versions/0670_grupos_atendimento.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = Base.metadata.schema
    return mod


@pytest.fixture(autouse=True)
async def _sem_sobra(db, migracao):
    """A faxina da bateria não apaga os grupos nem a tabela da volta: aqui, antes e depois."""

    async def limpar():
        await db.rollback()
        await db.execute(text(f'DROP TABLE IF EXISTS "{migracao.SCHEMA}".{migracao.ANTES}'))
        await db.execute(text(f'DELETE FROM "{migracao.SCHEMA}".acesso_grupos'))
        await db.commit()

    await limpar()
    yield
    await limpar()


async def _passo(db, mod, nome: str) -> None:
    def _rodar(conn):
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()
    db.expire_all()


async def _producao(db, make_user, monkeypatch, *, fora: tuple[int, ...] = ()) -> None:
    monkeypatch.setattr(get_settings(), "owner_open_id", DONO)
    for gid, (nome, telas) in GRUPOS.items():
        if gid not in fora:
            db.add(AcessoGrupo(id=gid, nome=nome, descricao=f"o {nome}", permissoes=_caixas(telas)))
    await db.commit()
    for nome, (grupos, tags, *_resto) in PESSOAS.items():
        grupos = [g for g in grupos if g not in fora]
        # `controle_estoque_pedidos_layout` e `atendimento_email_leitura`: o que não é de grupo.
        soltas = {"controle_estoque_pedidos_layout": True}
        if nome == "cairo sa":
            soltas["atendimento_email_leitura"] = {"view": True, "edit": False, "delete": False}
        u = await make_user(
            role=UserRole.USER,
            permissions=acesso_grupos.calcular(soltas, [_caixas(GRUPOS[g][1]) for g in grupos])
            if grupos
            else {},
        )
        u.name, u.stock_tags = nome, tags
        if nome == "bill gates":
            u.open_id = DONO
        for g in grupos:
            db.add(AcessoGrupoMembro(grupo_id=g, user_id=u.id))
    # Um administrador e uma pessoa suspensa: nada muda para eles.
    await make_user(role=UserRole.ADMIN)
    await make_user(role=UserRole.USER, status=UserStatus.SUSPENDED)
    await db.commit()


async def _retrato(db) -> dict:
    """Tudo o que a migração pode tocar, menos o updated_at."""
    db.expire_all()
    grupos = (await db.execute(select(AcessoGrupo).order_by(AcessoGrupo.id))).scalars().all()
    membros = (await db.execute(select(AcessoGrupoMembro))).scalars().all()
    pessoas = (await db.execute(select(User))).scalars().all()
    return {
        "grupos": [(g.id, g.nome, g.descricao, g.permissoes, g.created_at) for g in grupos],
        "membros": sorted((m.grupo_id, str(m.user_id), str(m.created_at)) for m in membros),
        "pessoas": {str(p.id): p.permissions for p in pessoas},
    }


async def _pessoas(db) -> dict[str, User]:
    db.expire_all()
    return {u.name: u for u in (await db.execute(select(User))).scalars() if u.name in PESSOAS}


async def test_ninguem_perde_tela_e_cada_um_abre_o_esperado(
    db, make_user, monkeypatch, migracao, capsys
):
    await _producao(db, make_user, monkeypatch)
    via = {n: _via_antes(u) for n, u in (await _pessoas(db)).items()}
    telas_antes = {n: dict(u.permissions) for n, u in (await _pessoas(db)).items()}

    await _passo(db, migracao, "upgrade")

    for nome, u in (await _pessoas(db)).items():
        grupos, _tags, abas, devolucao = PESSOAS[nome]
        assert acesso.abas(u) == abas, nome
        # Quem via o Atendimento continua vendo tudo; quem não via (o operador), continua sem.
        assert via[nome] is bool(abas), nome
        assert erp_acesso.ve_devolucao(u) is devolucao, nome
        # As outras telas da pessoa: iguais, uma por uma.
        fora = lambda p: {k: v for k, v in p.items() if k not in migracao.CHAVES}  # noqa: E731
        assert fora(u.permissions) == fora(telas_antes[nome]), nome
        if grupos:
            for chave in migracao.MARCAR:
                assert u.permissions[chave] == {"view": True, "edit": False, "delete": False}, nome
            assert u.permissions["atendimento_email"]["view"] is False, nome
            # O mesmo resultado da conta de sempre (a tela de grupos, depois, não acha diferença).
            dela = [
                g.permissoes
                for g in (
                    await db.execute(
                        select(AcessoGrupo)
                        .join(AcessoGrupoMembro)
                        .where(AcessoGrupoMembro.user_id == u.id)
                    )
                ).scalars()
            ]
            assert acesso_grupos.calcular(u.permissions, dela) == u.permissions, nome
        else:
            assert u.permissions == {}, nome

    nomes = [g.nome for g in (await db.execute(select(AcessoGrupo))).scalars()]
    assert sorted(nomes) == sorted(n for i, (n, _t) in GRUPOS.items() if i != 3)
    de_vendas = (
        await db.execute(
            select(User.name).join(AcessoGrupoMembro).where(AcessoGrupoMembro.grupo_id == 2)
        )
    ).scalars()
    assert sorted(de_vendas) == ["israel", "londres", "marrocos"]
    log = capsys.readouterr().out
    assert "israel: ganha atendimento_caixa, atendimento_metricas; perde atendimento_email\n" in log
    assert "azeroth: ganha atendimento_caixa, atendimento_metricas; perde nada\n" in log
    assert "6 grupos marcados, 11 pessoas refeitas, grupo 3 apagado" in log
    assert "bill gates" not in log


async def test_desce_igual(db, make_user, monkeypatch, migracao):
    await _producao(db, make_user, monkeypatch)
    antes = await _retrato(db)
    await _passo(db, migracao, "upgrade")
    assert await _retrato(db) != antes
    await _passo(db, migracao, "downgrade")
    assert await _retrato(db) == antes
    # E sobe de novo.
    await _passo(db, migracao, "upgrade")
    await _passo(db, migracao, "downgrade")
    assert await _retrato(db) == antes


async def test_descer_guarda_o_que_o_administrador_mudou_depois(
    db, make_user, monkeypatch, migracao
):
    await _producao(db, make_user, monkeypatch)
    await _passo(db, migracao, "upgrade")
    vendas = await db.get(AcessoGrupo, 2)
    vendas.permissoes = {**vendas.permissoes, "margem": {"view": True, "edit": False}}
    await db.commit()
    londres = (await _pessoas(db))["londres"]
    londres.permissions = {**londres.permissions, "margem": {"view": True, "edit": False}}
    await db.commit()

    await _passo(db, migracao, "downgrade")

    vendas = await db.get(AcessoGrupo, 2)
    assert vendas.permissoes["margem"]["view"] is True
    assert "atendimento_caixa" not in vendas.permissoes
    londres = (await _pessoas(db))["londres"]
    assert londres.permissions["margem"]["view"] is True
    assert londres.permissions["atendimento_caixa"]["view"] is False


async def test_descer_para_se_o_grupo_ja_voltou(db, make_user, monkeypatch, migracao):
    await _producao(db, make_user, monkeypatch)
    await _passo(db, migracao, "upgrade")
    db.add(AcessoGrupo(id=90, nome="e-mail do ATENDIMENTO", permissoes={}))
    await db.commit()
    antes = await _retrato(db)
    with pytest.raises(RuntimeError, match="já existe um grupo"):
        await _passo(db, migracao, "downgrade")
    await db.rollback()
    assert await _retrato(db) == antes


async def _renomeia(db):
    (await db.get(AcessoGrupo, 6)).nome = "Outro nome"


async def _grupo_a_mais(db):
    db.add(AcessoGrupo(id=8, nome="Novo", permissoes=_caixas("margem:v")))


async def _grupo_a_menos(db):
    await db.delete(await db.get(AcessoGrupo, 4))


async def _email_com_outra_tela(db):
    (await db.get(AcessoGrupo, 3)).permissoes = _caixas("atendimento_email:ve margem:v")


async def _outra_pessoa_no_email(db):
    db.add(AcessoGrupoMembro(grupo_id=3, user_id=(await _pessoas(db))["londres"].id))


async def _email_vazio(db):
    await db.execute(text(f'DELETE FROM "{Base.metadata.schema}".acesso_grupo_membros'))


async def _israel_fora_de_vendas(db):
    israel = (await _pessoas(db))["israel"]
    await db.delete(await db.get(AcessoGrupoMembro, (2, israel.id)))


@pytest.mark.parametrize(
    ("estraga", "recado"),
    [
        (_renomeia, r"os grupos \[6\] não são os conferidos"),
        (_grupo_a_mais, r"os grupos \[8\] não são os conferidos"),
        (_grupo_a_menos, r"os grupos \[4\] não são os conferidos"),
        (_email_com_outra_tela, "o grupo 3 libera mais que o e-mail"),
        (_outra_pessoa_no_email, "no grupo 3 tinha de haver só israel"),
        (_email_vazio, "no grupo 3 tinha de haver só israel"),
        (_israel_fora_de_vendas, "no grupo 3 tinha de haver só israel"),
    ],
)
async def test_para_sem_mudar_nada_se_nao_bater(
    db, make_user, monkeypatch, migracao, estraga, recado
):
    await _producao(db, make_user, monkeypatch)
    await estraga(db)
    await db.commit()
    antes = await _retrato(db)
    with pytest.raises(RuntimeError, match=recado):
        await _passo(db, migracao, "upgrade")
    await db.rollback()
    assert await _retrato(db) == antes
    tabela = text(f"SELECT to_regclass('{migracao.SCHEMA}.{migracao.ANTES}')")
    assert await db.scalar(tabela) is None


async def test_sem_grupo_nenhum_sobe_e_desce(db, make_user, migracao):
    await make_user(role=UserRole.USER, permissions={"margem": {"view": True}})
    antes = await _retrato(db)
    await _passo(db, migracao, "upgrade")
    await _passo(db, migracao, "downgrade")
    assert await _retrato(db) == antes


def test_a_cadeia_e_as_colunas_das_tabelas(migracao):
    assert migracao.revision == "0670_grupos_atendimento"
    assert migracao.down_revision == "0669_fim_da_trava_de_video"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    # A conta da migração é a de services/acesso_grupos, e as duas chaves são telas de grupo.
    m = _caixas("atendimento_caixa:e margem:v")
    for chave in migracao.CHAVES:
        assert chave in acesso_grupos.TELAS
        assert migracao._soma([m, {}], chave) == acesso_grupos.soma([m, {}])[chave]
    # Nenhuma das três mexe nas colunas das tabelas: o israel fica com as mesmas sem o grupo 3.
    vendas, email = _caixas(GRUPOS[2][1]), _caixas(GRUPOS[3][1])
    marcado = {**vendas, **_caixas("atendimento_caixa:v atendimento_metricas:v")}
    assert acesso_colunas.resultado([(vendas, {}), (email, {})]) == acesso_colunas.resultado(
        [(marcado, {})]
    )


def test_o_operador_continua_operador_com_as_duas_marcadas():
    u = SimpleNamespace(
        id=uuid4(),
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        open_id="x",
        stock_tags=["ci"],
        permissions=_caixas("controle_estoque:vex atendimento_caixa:v atendimento_metricas:v"),
    )
    assert acesso.operador_de_estoque(u) and acesso.abas(u) == []
