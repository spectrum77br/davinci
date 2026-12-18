"""M-728 (10/12/2026): o Gerente da Contas (Financeiro › Contas › Gerente, Tarefas e Resumo) com a
lista PRÓPRIA.

Pedido do dono: a aba "Gerente" depois de Receber, no formato da Vendas, com as colunas Centro de
custo, Agente, Tarefa, Frequência e Observação. O centro de custo é o do CADASTRO de centros
(vários, opcional; não o `segments` da Vendas); o Agente é o tipo ("Todos", "Só fornecedores", "Só
clientes") e, se marcados, só alguns nomes de Cadastros › Financeiro › Fornecedor / Cliente. A
Observação é Cobrança Nenhuma/Usuário e Informativo Nenhum/Usuário. O Resumo nasce vazio (nada grava
nele, como na Marketing). "A permissão é a mesma de quem vê a Contas": SÓ o administrador (ver e
mexer); quem não é leva o 403 {"code": "admin_only"} da Contas.

Aqui: a 0612 (uma ponta só; as colunas novas nascem vazias e "todos"; os CHECKs, inclusive o
da Observação da Contas; desce e sobe); a regra da área; as regras do Incluir e da edição (as frases
do 422) e as das outras áreas (Vendas e Marketing recusam centro do cadastro e Agente; a Vendas
igual); a lista, as opções e o Resumo da Contas não se misturam; quem lê e quem leva 403; o disparo
(uma mensagem ao usuário com "Centro de custo" e "Agente", sem linha no Resumo; desligado, nada;
equipe/plataforma forçadas no banco, nada; o agente que saiu do cadastro nunca vira "Todos") e os
cadastros (o fornecedor/cliente e o centro marcados numa tarefa da Contas não saem).
"""

# ruff: noqa: S608, F811
from __future__ import annotations

import asyncio
import importlib.util
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AlertType,
    Base,
    CentroCusto,
    Marca,
    PricingTarefa,
    PricingTarefaResumo,
    Segment,
    UserRole,
)
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroConta
from app.models.pricing_tarefa import (
    AGENTE_CLIENTE,
    AGENTE_FORNECEDOR,
    AGENTE_TODOS,
    AREA_CONTAS,
    AREAS_SEM_CENTRO,
    CONTAS_OBSERVACAO,
    SO_NA_CONTAS,
    TIPOS_AGENTE,
)
from app.services import financeiro_agentes, gerentes
from app.services import precos_tarefas as svc
from app.services import precos_tarefas_disparo as disparo
from app.services.threema_catalogo import K
from tests.test_precos_tarefas import TAREFA, VER, _corpo, _pessoa, cenario  # noqa: F401
from tests.test_precos_tarefas_disparo import (  # noqa: F401 — fixtures (o falso é autouse)
    CINCO,
    _alertas,
    _linhas,
    _tarefa,
    _Threema,
    c,
    sp,
    threema_falso,
)
from tests.test_threema_resolver import semeado

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0612_pricing_tarefas_contas.py"
REVISAO = "0612_pricing_tarefas_contas"
INFO = "Informativo, sem cobrança"
LINK = "/financeiro/contas/gerente?gerente=resumo"
TUDO = {"view": True, "edit": True, "delete": True}
ADMIN_ONLY = {"code": "admin_only"}
TEXTO = "Conferir os boletos 1.vencidos 2.a vencer"
# A mensagem da tarefa (como na cobrança da Vendas: um item por linha).
CORPO_DA_MENSAGEM = "Tarefa: Conferir os boletos\n1. vencidos\n2. a vencer"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0612", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ a migration 0612


def test_0612_uma_ponta_so_depois_da_0611():
    mod = _carregar()
    assert mod.revision == REVISAO
    # Linear: depois da ponta do main de 10/12 (0611, Garantia), com a Gerente (0608/0609) e a
    # Financeiro (0606/0607) antes.
    assert mod.down_revision == "0611_garantia_sac_custo"
    assert mod.TIPOS_AGENTE == TIPOS_AGENTE == ("todos", "fornecedor", "cliente")
    # O texto dos CHECKs é o do model.
    checks = dict(mod.CHECKS)
    assert checks == {
        "ck_pricing_tarefas_agente_tipo": "agente_tipo IN ('todos', 'fornecedor', 'cliente')",
        "ck_pricing_tarefas_so_na_contas": SO_NA_CONTAS,
        "ck_pricing_tarefas_contas_observacao": CONTAS_OBSERVACAO,
    }
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    pontas = roteiro.get_heads()
    assert len(pontas) == 1, pontas
    corrente = {r.revision for r in roteiro.walk_revisions("base", pontas[0])}
    assert pontas[0] == REVISAO
    assert {
        REVISAO,
        "0611_garantia_sac_custo",
        "0609_pricing_tarefas_marketing",
        "0608_pricing_tarefas_area",
        "0607_financeiro_contas",
    } <= corrente


@pytest.mark.asyncio
async def test_0612_colunas_vazias_checks_desce_e_sobe(db: AsyncSession, capsys):
    mod = _carregar()
    rascunho = f"{Base.metadata.schema}_m0612"
    tabela = f'"{rascunho}".pricing_tarefas'
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # Só o que a 0612 toca (e o que os CHECKs dela leem).
    await db.execute(
        text(
            f"CREATE TABLE {tabela} (id uuid PRIMARY KEY, tarefa text, "
            "area text NOT NULL DEFAULT 'vendas', cobranca_tipo text NOT NULL DEFAULT 'equipe', "
            "informativo_tipo text NOT NULL DEFAULT 'nenhum')"
        )
    )
    for i in range(5):
        await db.execute(
            text(f"INSERT INTO {tabela} (id, tarefa) VALUES (:i, :t)"),
            {"i": uuid.uuid4(), "t": f"tarefa {i}"},
        )
    # Uma tarefa da Contas de antes (a M-722 já deixava gravar sem centro): Nenhuma/Usuário.
    await db.execute(
        text(
            f"INSERT INTO {tabela} (id, tarefa, area, cobranca_tipo, informativo_tipo) "
            "VALUES (:i, 'contas', 'contas', 'nenhuma', 'usuario')"
        ),
        {"i": uuid.uuid4()},
    )
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    async def _passo(passo: str) -> None:
        conn = await db.connection()
        await conn.run_sync(_rodar, passo)
        await db.commit()

    async def _gravar(**kw: Any) -> None:
        campos = {"id": uuid.uuid4(), "tarefa": "x", **kw}
        nomes = ", ".join(campos)
        valores = ", ".join(f":{k}" for k in campos)
        await db.execute(text(f"INSERT INTO {tabela} ({nomes}) VALUES ({valores})"), campos)
        await db.commit()

    async def _recusa(**kw: Any) -> None:
        with pytest.raises(IntegrityError):
            await _gravar(**kw)
        await db.rollback()

    um, dois = uuid.uuid4(), uuid.uuid4()
    mod.SCHEMA = rascunho
    try:
        await _passo("upgrade")
        linhas = (
            await db.execute(
                text(f"SELECT centro_custo_ids, agente_tipo, agente_ids FROM {tabela}")
            )
        ).all()
        assert len(linhas) == 6
        assert {(tuple(cc), t, tuple(a)) for cc, t, a in linhas} == {((), "todos", ())}
        validados = (
            await db.execute(
                text(
                    "SELECT co.conname, co.convalidated FROM pg_constraint co "
                    "JOIN pg_namespace n ON n.oid = co.connamespace "
                    "WHERE n.nspname = :s AND co.contype = 'c'"
                ),
                {"s": rascunho},
            )
        ).all()
        assert dict(validados) == {
            "ck_pricing_tarefas_agente_tipo": True,
            "ck_pricing_tarefas_so_na_contas": True,
            "ck_pricing_tarefas_contas_observacao": True,
        }
        # A Contas: centros, tipo e agentes; cobrança Nenhuma/Usuário, informativo Nenhum/Usuário.
        await _gravar(
            area="contas",
            cobranca_tipo="usuario",
            informativo_tipo="nenhum",
            centro_custo_ids=[um, dois],
            agente_tipo="fornecedor",
            agente_ids=[um],
        )
        await _recusa(area="contas", cobranca_tipo="nenhuma", agente_tipo="xyz")
        await _recusa(area="contas", cobranca_tipo="equipe")
        await _recusa(area="contas", cobranca_tipo="plataforma")
        await _recusa(area="contas", cobranca_tipo="nenhuma", informativo_tipo="equipe")
        # As outras áreas: sem centro do cadastro, sem agentes e só "todos"; a cobrança de sempre.
        await _gravar(area="vendas", cobranca_tipo="equipe", informativo_tipo="equipe")
        await _gravar(area="marketing", cobranca_tipo="nenhuma")
        for area in ("vendas", "marketing", "estoque"):
            await _recusa(area=area, centro_custo_ids=[um])
            await _recusa(area=area, agente_ids=[um])
            await _recusa(area=area, agente_tipo="cliente")

        await _passo("downgrade")
        assert "[0612] 2 tarefa(s) da Contas ficam" in capsys.readouterr().out
        total = (await db.execute(text(f"SELECT count(*) FROM {tabela}"))).scalar_one()
        assert total == 9
        colunas = (
            await db.execute(
                text(
                    "SELECT column_name FROM information_schema.columns WHERE table_schema = :s "
                    "AND column_name IN ('centro_custo_ids', 'agente_tipo', 'agente_ids')"
                ),
                {"s": rascunho},
            )
        ).all()
        assert colunas == []
        restam = (
            await db.execute(
                text(
                    "SELECT count(*) FROM pg_constraint co "
                    "JOIN pg_namespace n ON n.oid = co.connamespace "
                    "WHERE n.nspname = :s AND co.contype = 'c'"
                ),
                {"s": rascunho},
            )
        ).scalar_one()
        assert restam == 0
        # Sem o CHECK, a Contas grava 'equipe' (por isso o upgrade de novo precisa dela fora).
        await _gravar(area="contas", cobranca_tipo="equipe")
        await db.execute(
            text(f"DELETE FROM {tabela} WHERE cobranca_tipo = 'equipe' AND area = 'contas'")
        )
        await db.commit()

        await _passo("upgrade")
        await _gravar(area="contas", cobranca_tipo="nenhuma", agente_tipo="cliente")
        await _recusa(area="contas", cobranca_tipo="equipe")
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ------------------------------------------------------------------ a regra da área


def test_a_contas_tem_tela_e_regra_so_administrador():
    assert AREA_CONTAS == "contas"
    # M-801: a Valuation e a Compras também são sem centro; M-825: o Jurídico também.
    assert AREAS_SEM_CENTRO == ("marketing", "contas", "valuation", "compras", "juridico")
    assert "contas" in gerentes.AREAS_COM_TELA
    assert gerentes.validar_area("contas") == "contas"
    regra = gerentes.REGRAS["contas"]
    assert (regra.nome, regra.recurso_tarefas, regra.recurso_resumo) == (
        "Contas",
        "financeiro_contas",
        "financeiro_contas",
    )
    assert regra.so_administrador and not regra.aviso_so_quem_ve
    # As 4 de antes, iguais (nenhuma é "só administrador").
    for area in ("vendas", "estoque", "marketing", "conciliacao"):
        assert not gerentes.REGRAS[area].so_administrador
    assert not gerentes.aviso_so_quem_ve("contas")
    assert gerentes.no_aviso("contas") == "Contas › Gerente · "
    assert gerentes.link_do_resumo("contas") == LINK
    assert disparo.link_do_resumo(None, "contas") == LINK
    assert disparo.link_do_resumo("celular", "contas") == LINK

    admin = _pessoa("admin", role=UserRole.ADMIN)
    tudo = _pessoa(
        "financeiro",
        permissions={
            "faturas": TUDO,
            "valuation": TUDO,
            "tabela_precos_tarefas": TUDO,
            "tabela_precos": TUDO,
            "marketing_criativos": TUDO,
            "conciliacao": TUDO,
        },
    )
    nada = _pessoa("nada")
    for quem in (tudo, nada):
        assert not regra.tarefas(quem) and not regra.resumo(quem)
        for oque in ("tarefas", "resumo"):
            assert not gerentes.pode_ver(quem, "contas", oque)
            with pytest.raises(HTTPException) as e:
                gerentes.exigir(quem, "contas", oque)
            assert (e.value.status_code, e.value.detail) == (403, ADMIN_ONLY)
        assert "contas" not in gerentes.areas_do_resumo(quem)
    assert gerentes.pode_ver(admin, "contas", "tarefas") and gerentes.pode_ver(
        admin, "contas", "resumo"
    )
    gerentes.exigir(admin, "contas", "tarefas")
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. As outras áreas levam o mesmo
    # 403 da Contas (até 12/12, o 403 de antes, com o recurso da tela: `marketing_criativos`).
    with pytest.raises(HTTPException) as e:
        gerentes.exigir(nada, "marketing", "tarefas")
    assert (e.value.status_code, e.value.detail) == (403, ADMIN_ONLY)


def test_historico_e_o_texto_do_agente():
    from app.historico import nomes

    assert nomes.tela_da_pagina("/financeiro/contas/gerente") == "Financeiro › Contas › Gerente"
    assert nomes.GERENTE_DAS_AREAS["contas"] == "Financeiro › Contas"
    um, dois, sumiu = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    nomes_ag = {um: "zeca", dois: "Alibaba"}
    # Sem nenhum marcado: o do tipo.
    assert svc.rotulo_do_agente(AGENTE_TODOS, [], nomes_ag) == "Todos"
    assert svc.rotulo_do_agente(AGENTE_FORNECEDOR, None, nomes_ag) == "Fornecedores"
    assert svc.rotulo_do_agente(AGENTE_CLIENTE, (), nomes_ag) == "Clientes"
    # Com marcados: os nomes A–Z; o que saiu do cadastro nunca vira o rótulo do tipo.
    assert svc.rotulo_do_agente(AGENTE_CLIENTE, [um, dois, um], nomes_ag) == "Alibaba, zeca"
    assert svc.rotulo_do_agente(AGENTE_CLIENTE, [sumiu], nomes_ag) == "(agente excluído)"
    assert svc.rotulo_do_agente(AGENTE_TODOS, [sumiu, um], nomes_ag) == "zeca, (agente excluído)"
    # O texto do uso nos cadastros (a M-726 igual sem tarefa).
    assert financeiro_agentes.texto_dos_usos(0) == "sem uso"
    assert financeiro_agentes.texto_dos_usos(3) == "em uso em 3 contas"
    assert financeiro_agentes.texto_dos_usos(1) == "em uso em 1 conta"
    assert financeiro_agentes.texto_dos_usos(0, 1) == "em uso em 1 tarefa da Contas › Gerente"
    assert (
        financeiro_agentes.texto_dos_usos(2, 3)
        == "em uso em 2 contas e 3 tarefas da Contas › Gerente"
    )
    assert financeiro_agentes.frase_dos_usos(0, 2) == "Em uso em 2 tarefas da Contas › Gerente."


@pytest.mark.asyncio
async def test_o_check_da_area_aceita_contas_e_recusa_xyz(db: AsyncSession, cenario):
    def _t(area: str, **kw: Any) -> PricingTarefa:
        return PricingTarefa(area=area, tarefa="x", vezes_por_dia=1, cobranca_tipo="nenhuma", **kw)

    db.add(_t("contas", segment_id=None))
    await db.commit()
    db.add(_t("xyz", segment_id=cenario["celular"].id))
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
    # O banco recusa a cobrança por equipe numa tarefa da Contas (o CHECK da Observação).
    t = _t("contas")
    t.cobranca_tipo = "equipe"
    db.add(t)
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()


# ------------------------------------------------------------------ as rotas


@pytest.fixture
async def cadastros(db: AsyncSession, cenario) -> dict[str, Any]:
    """Os centros do cadastro (Celular e Eletro com a raiz do cenário, Mala com a sua, Brinquedos
    sem raiz) e os agentes de Cadastros › Financeiro (2 fornecedores e 2 clientes). O Insumos o
    teste cria pela rota."""
    mala = Segment(name="Mala", slug="mala", sort_order=2)
    db.add(mala)
    await db.flush()
    centros = {
        "Celular": CentroCusto(nome="Celular", segment_id=cenario["celular"].id, fixo=True),
        "Eletro": CentroCusto(nome="Eletro", segment_id=cenario["eletro"].id, fixo=True),
        "Mala": CentroCusto(nome="Mala", segment_id=mala.id, fixo=True),
        "Brinquedos": CentroCusto(nome="Brinquedos"),
    }
    agentes = {
        "hostinguer": FinanceiroAgente(papel="fornecedor", nome="hostinguer"),
        "Alibaba": FinanceiroAgente(papel="fornecedor", nome="Alibaba"),
        "Loja Teste": FinanceiroAgente(papel="cliente", nome="Loja Teste"),
        "zeca": FinanceiroAgente(papel="cliente", nome="zeca"),
    }
    db.add_all([*centros.values(), *agentes.values()])
    await db.commit()
    return {
        "centros": {n: x.id for n, x in centros.items()},
        "agentes": {n: x.id for n, x in agentes.items()},
    }


async def _insumos(client: AsyncClient) -> str:
    """O centro novo "Insumos", criado pela rota do cadastro (sem raiz)."""
    r = await client.post("/api/centros-custo", json={"nome": "Insumos"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _ids(b: dict, chave: str, *nomes: str) -> list[str]:
    return [str(b[chave][n]) for n in nomes]


def _contas(**kw: Any) -> dict[str, Any]:
    """O corpo do Incluir da Contas (o da tela)."""
    corpo: dict[str, Any] = {
        "area": "contas",
        "centro_custo_ids": [],
        "agente_tipo": "todos",
        "agente_ids": [],
        "tarefa": TEXTO,
        "vezes_por_dia": 1,
        "fim_de_semana": False,
        "cobranca_tipo": "nenhuma",
        "informativo_tipo": "nenhum",
        "dia_da_semana": None,
    }
    corpo.update(kw)
    return corpo


async def _quantas(db: AsyncSession) -> int:
    await db.commit()
    return len((await db.execute(text("SELECT id FROM pricing_tarefas"))).all())


@pytest.mark.asyncio
async def test_incluir_e_editar_na_contas(
    client: AsyncClient, auth_as, cenario, cadastros, db: AsyncSession
):
    c, b = cenario, cadastros
    auth_as(c["admin"])
    insumos = await _insumos(client)

    # O padrão: sem centro, "Todos", Nenhuma e Nenhum.
    r = await client.post("/api/pricing/tarefas", json=_contas())
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["area"] == "contas"
    assert (t["segment_id"], t["segment_ids"], t["plataformas"], t["contas"]) == (None, [], [], [])
    assert (t["centro_custo_ids"], t["centros_custo"]) == ([], [])
    assert (t["agente_tipo"], t["agente_ids"], t["agentes"]) == ("todos", [], [])
    assert (t["cobranca_tipo"], t["informativo_tipo"]) == ("nenhuma", "nenhum")
    assert (t["marcas"], t["redes"]) == ([], [])

    # Vários centros (o repetido conta uma vez; o novo "Insumos" também), dois marcados, cobrança e
    # informativo a um usuário. M-1099 (18/12/2026): o tipo que vier ("fornecedor", da tela antiga)
    # é aceito e gravado "todos" (o papel não separa mais os parceiros).
    celular, eletro = _ids(b, "centros", "Celular", "Eletro")
    forn = _ids(b, "agentes", "hostinguer", "Alibaba")
    r = await client.post(
        "/api/pricing/tarefas",
        json=_contas(
            centro_custo_ids=[insumos, celular, insumos],
            agente_tipo="fornecedor",
            agente_ids=[*forn, forn[0]],
            cobranca_tipo="usuario",
            cobranca_usuario_id=str(c["londres"].id),
            informativo_tipo="usuario",
            informativo_usuario_id=str(c["israel"].id),
        ),
    )
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["centro_custo_ids"] == [insumos, celular]
    # Os centros na ordem do cadastro (Celular antes do Insumos); os agentes A–Z.
    assert [x["nome"] for x in t["centros_custo"]] == ["Celular", "Insumos"]
    assert t["agente_tipo"] == "todos"
    assert t["agente_ids"] == forn
    assert [(x["nome"], x["papel"]) for x in t["agentes"]] == [
        ("Alibaba", "fornecedor"),
        ("hostinguer", "fornecedor"),
    ]
    assert (t["cobranca_tipo"], t["cobranca_usuario"]["nome"]) == ("usuario", "londres")
    assert (t["informativo_tipo"], t["informativo_usuario"]["nome"]) == ("usuario", "israel")
    url = f"/api/pricing/tarefas/{t['id']}"

    async def _patch(corpo: dict) -> dict:
        r = await client.patch(url, json=corpo)
        assert r.status_code == 200, (corpo, r.text)
        return r.json()

    # M-1099: qualquer parceiro junto (o papel não separa); mandar o tipo (a tela antiga) não tira
    # ninguém e o gravado segue "todos".
    loja = str(b["agentes"]["Loja Teste"])
    x = await _patch({"agente_tipo": "todos", "agente_ids": [forn[0], loja]})
    assert [a["nome"] for a in x["agentes"]] == ["hostinguer", "Loja Teste"]
    for tipo in ("fornecedor", "cliente"):
        x = await _patch({"agente_tipo": tipo})
        assert (x["agente_tipo"], x["agente_ids"]) == ("todos", [forn[0], loja]), tipo
    x = await _patch({"agente_ids": [loja]})
    assert [a["nome"] for a in x["agentes"]] == ["Loja Teste"]
    # null no tipo da edição não mexe; mexer só no texto não mexe no resto.
    x = await _patch({"agente_tipo": None, "tarefa": "Outra"})
    assert (x["agente_tipo"], x["agente_ids"], x["tarefa"]) == ("todos", [loja], "Outra")
    assert x["centro_custo_ids"] == [insumos, celular]
    # O centro: trocar, tirar todos.
    x = await _patch({"centro_custo_ids": [eletro]})
    assert [c_["nome"] for c_ in x["centros_custo"]] == ["Eletro"]
    x = await _patch({"centro_custo_ids": []})
    assert (x["centro_custo_ids"], x["centros_custo"]) == ([], [])
    # A cobrança e o informativo: Nenhuma e Nenhum limpam o usuário.
    x = await _patch({"cobranca_tipo": "nenhuma", "informativo_tipo": "nenhum"})
    assert (x["cobranca_tipo"], x["cobranca_usuario"], x["informativo_usuario"]) == (
        "nenhuma",
        None,
        None,
    )

    antes = await _quantas(db)
    cliente = _ids(b, "agentes", "Loja Teste")
    recusas = [
        (_contas(plataformas=["amazon"]), svc.FRASE_CONTAS_SEM_PLATAFORMA),
        (_contas(conta_ids=[str(c["contas"]["kia"].id)]), svc.FRASE_CONTAS_SEM_PLATAFORMA),
        (_contas(segment_id=str(c["celular"].id)), svc.FRASE_CONTAS_SEM_PLATAFORMA),
        (_contas(segment_ids=[str(c["celular"].id)]), svc.FRASE_CONTAS_SEM_PLATAFORMA),
        (_contas(marca_ids=[str(uuid.uuid4())]), svc.FRASE_SO_NA_MARKETING),
        (_contas(redes=["tiktok"]), svc.FRASE_SO_NA_MARKETING),
        (_contas(cobranca_tipo="plataforma"), svc.FRASE_COBRANCA_DA_CONTAS),
        (_contas(cobranca_tipo="equipe"), svc.FRASE_COBRANCA_DA_CONTAS),
        (_contas(cobranca_tipo=None), "Cobrança inválida."),
        (_contas(cobranca_tipo="usuario"), "Escolha o usuário da cobrança."),
        (_contas(informativo_tipo="equipe"), svc.FRASE_INFORMATIVO_DA_AREA),
        (_contas(agente_ids=[str(uuid.uuid4())]), svc.FRASE_AGENTE_INVALIDO),
        (_contas(centro_custo_ids=[celular, str(uuid.uuid4())]), svc.FRASE_CENTRO_CUSTO_INVALIDO),
    ]
    for corpo, frase in recusas:
        r = await client.post("/api/pricing/tarefas", json=corpo)
        assert (r.status_code, r.json()["detail"]) == (422, frase), corpo
    # O tipo de agente fora dos 3 (o corpo recusa).
    r = await client.post("/api/pricing/tarefas", json=_contas(agente_tipo="xyz"))
    assert r.status_code == 422
    for corpo, frase in [
        ({"plataformas": ["amazon"]}, svc.FRASE_CONTAS_SEM_PLATAFORMA),
        ({"segment_ids": [str(c["celular"].id)]}, svc.FRASE_CONTAS_SEM_PLATAFORMA),
        ({"cobranca_tipo": "equipe"}, svc.FRASE_COBRANCA_DA_CONTAS),
        ({"cobranca_tipo": "plataforma"}, svc.FRASE_COBRANCA_DA_CONTAS),
        ({"informativo_tipo": "equipe"}, svc.FRASE_INFORMATIVO_DA_AREA),
        ({"agente_ids": [str(uuid.uuid4())]}, svc.FRASE_AGENTE_INVALIDO),
        ({"centro_custo_ids": [str(uuid.uuid4())]}, svc.FRASE_CENTRO_CUSTO_INVALIDO),
        ({"marca_ids": [str(uuid.uuid4())]}, svc.FRASE_SO_NA_MARKETING),
    ]:
        r = await client.patch(url, json=corpo)
        assert (r.status_code, r.json()["detail"]) == (422, frase), corpo
    r = await client.patch(url, json={"agente_tipo": "xyz"})
    assert r.status_code == 422
    assert await _quantas(db) == antes
    # Nada mudou na tarefa recusada.
    x = (await client.get("/api/pricing/tarefas", params={"area": "contas"})).json()
    gravada = next(y for y in x if y["id"] == t["id"])
    assert (gravada["agente_tipo"], gravada["agente_ids"], gravada["cobranca_tipo"]) == (
        "todos",
        [loja],
        "nenhuma",
    )
    # M-1099: "Só fornecedores" com um cliente marcado (a tela antiga) passa e grava "todos".
    r = await client.post(
        "/api/pricing/tarefas", json=_contas(agente_tipo="fornecedor", agente_ids=cliente)
    )
    assert (r.status_code, r.json()["agente_tipo"], r.json()["agente_ids"]) == (
        201,
        "todos",
        cliente,
    ), r.text


@pytest.mark.asyncio
async def test_vendas_e_marketing_recusam_centro_e_agente(
    client: AsyncClient, auth_as, cenario, cadastros, db: AsyncSession
):
    c, b = cenario, cadastros
    auth_as(c["admin"])
    celular = _ids(b, "centros", "Celular")
    forn = _ids(b, "agentes", "hostinguer")
    # A Vendas: as chaves novas com o padrão vazio passam e voltam vazias.
    r = await client.post(
        "/api/pricing/tarefas",
        json=_corpo(c, centro_custo_ids=[], agente_tipo="todos", agente_ids=[]),
    )
    assert r.status_code == 201, r.text
    vendas = r.json()
    assert (vendas["area"], vendas["segment_id"]) == ("vendas", str(c["celular"].id))
    assert [x["nome"] for x in vendas["contas"]] == ["atlas", "kia", "nexus", "vortan", "VR"]
    assert (vendas["centro_custo_ids"], vendas["centros_custo"]) == ([], [])
    assert (vendas["agente_tipo"], vendas["agente_ids"], vendas["agentes"]) == ("todos", [], [])
    # A Vendas sem as chaves novas, como a tela de hoje: igual.
    r = await client.post("/api/pricing/tarefas", json=_corpo(c, tarefa="Outra"))
    assert r.status_code == 201 and r.json()["agente_tipo"] == "todos"
    # As frases da Vendas, iguais.
    r = await client.post("/api/pricing/tarefas", json=_corpo(c, cobranca_tipo="xyz"))
    assert (r.status_code, r.json()["detail"]) == (422, "Cobrança inválida.")
    r = await client.post("/api/pricing/tarefas", json=_corpo(c, segment_id=None))
    assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_SEM_CENTRO)

    marca = Marca(nome="Poofy", slug=f"poofy-{uuid.uuid4().hex[:6]}")
    db.add(marca)
    await db.commit()
    mkt = {
        "area": "marketing",
        "marca_ids": [str(marca.id)],
        "redes": ["tiktok"],
        "tarefa": "Postar",
        "vezes_por_dia": 1,
        "informativo_tipo": "nenhum",
    }
    for corpo_extra in (
        {"centro_custo_ids": celular},
        {"agente_ids": forn},
        {"agente_tipo": "fornecedor"},
        {"agente_tipo": "cliente", "agente_ids": []},
    ):
        for area in ("vendas", "estoque"):
            r = await client.post("/api/pricing/tarefas", json=_corpo(c, area=area, **corpo_extra))
            assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_SO_NA_CONTAS), (
                area,
                corpo_extra,
            )
        r = await client.patch(f"/api/pricing/tarefas/{vendas['id']}", json=corpo_extra)
        assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_SO_NA_CONTAS), corpo_extra
        r = await client.post("/api/pricing/tarefas", json={**mkt, **corpo_extra})
        assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_SO_NA_CONTAS), corpo_extra
    # A Marketing com o padrão vazio passa (a tela dela não manda as chaves novas).
    r = await client.post(
        "/api/pricing/tarefas", json={**mkt, "centro_custo_ids": [], "agente_tipo": "todos"}
    )
    assert r.status_code == 201, r.text
    assert (r.json()["centros_custo"], r.json()["agente_tipo"]) == ([], "todos")
    # A Marketing continua recusando toda cobrança (a frase dela, não a da Contas).
    r = await client.post("/api/pricing/tarefas", json={**mkt, "cobranca_tipo": "usuario"})
    assert (r.status_code, r.json()["detail"]) == (422, svc.FRASE_SEM_COBRANCA_NA_AREA)


@pytest.mark.asyncio
async def test_a_lista_da_contas_e_propria(
    client: AsyncClient, auth_as, cenario, cadastros, db: AsyncSession
):
    c, b = cenario, cadastros
    auth_as(c["admin"])
    insumos = await _insumos(client)
    assert (await client.post("/api/pricing/tarefas", json=_corpo(c))).status_code == 201
    assert (
        await client.post("/api/pricing/tarefas", json=_corpo(c, area="estoque", tarefa="Estoque"))
    ).status_code == 201
    contas = (
        await client.post(
            "/api/pricing/tarefas",
            json=_contas(
                centro_custo_ids=[insumos, *_ids(b, "centros", "Celular")],
                agente_ids=_ids(b, "agentes", "zeca", "Alibaba"),
            ),
        )
    ).json()

    async def _tarefas(**params) -> list[str]:
        r = await client.get("/api/pricing/tarefas", params=params)
        assert r.status_code == 200, r.text
        return [t["tarefa"] for t in r.json()]

    assert await _tarefas() == [TAREFA]
    assert await _tarefas(area="estoque") == ["Estoque"]
    assert await _tarefas(area="contas") == [TEXTO]
    assert await _tarefas(area="marketing") == []
    # O centro da Vendas pedido é ignorado na Contas.
    assert await _tarefas(area="contas", dept="celular") == [TEXTO]
    assert await _tarefas(area="contas", segment_id=str(c["celular"].id)) == [TEXTO]

    # As opções: os centros na ordem do cadastro, os agentes A–Z, os usuários; nada da Vendas.
    r = await client.get("/api/pricing/tarefas/opcoes", params={"area": "contas"})
    assert r.status_code == 200, r.text
    o = r.json()
    assert [x["nome"] for x in o["centros_custo"]] == [
        "Celular",
        "Eletro",
        "Mala",
        "Brinquedos",
        "Insumos",
    ]
    assert [(x["nome"], x["papel"]) for x in o["agentes"]] == [
        ("Alibaba", "fornecedor"),
        ("hostinguer", "fornecedor"),
        ("Loja Teste", "cliente"),
        ("zeca", "cliente"),
    ]
    assert {x["id"] for x in o["agentes"]} == {str(i) for i in b["agentes"].values()}
    # M-1099 (18/12/2026): o parceiro INATIVO sai das opções; o já marcado numa tarefa continua
    # aparecendo nela.
    zeca = await db.get(FinanceiroAgente, b["agentes"]["zeca"])
    zeca.ativo = False
    await db.commit()
    o2 = (await client.get("/api/pricing/tarefas/opcoes", params={"area": "contas"})).json()
    assert [x["nome"] for x in o2["agentes"]] == ["Alibaba", "hostinguer", "Loja Teste"]
    lidas = (await client.get("/api/pricing/tarefas", params={"area": "contas"})).json()
    gravada = next(t for t in lidas if t["id"] == contas["id"])
    assert [x["nome"] for x in gravada["agentes"]] == ["Alibaba", "zeca"]
    zeca.ativo = True
    await db.commit()
    assert "heisenberg" in {u["nome"] for u in o["usuarios"]}
    assert (o["plataformas"], o["contas"], o["equipes"], o["marcas"], o["redes"]) == (
        [],
        [],
        [],
        [],
        [],
    )
    # As da Vendas e da Marketing, sem centros do cadastro nem agentes.
    r = await client.get("/api/pricing/tarefas/opcoes", params={"dept": "celular"})
    assert r.status_code == 200 and r.json()["plataformas"]
    assert (r.json()["centros_custo"], r.json()["agentes"]) == ([], [])
    r = await client.get("/api/pricing/tarefas/opcoes", params={"area": "marketing"})
    assert (r.json()["centros_custo"], r.json()["agentes"]) == ([], [])

    # O Resumo da Contas nasce vazio (nada grava nele).
    r = await client.get("/api/pricing/resumo", params={"area": "contas"})
    assert r.status_code == 200, r.text
    assert r.json() == {"linhas": [], "cortado": False}
    # Se uma linha existisse, viria com o centro e o Agente da tarefa (os de hoje).
    linha = PricingTarefaResumo(
        lote_id=uuid.uuid4(),
        tarefa_id=uuid.UUID(contas["id"]),
        plataforma="—",
        conta="—",
        tarefa=TEXTO,
        modo="usuario",
        erro=False,
        area="contas",
    )
    db.add(linha)
    await db.commit()
    r = await client.get("/api/pricing/resumo", params={"area": "contas"})
    (x,) = r.json()["linhas"]
    assert (x["centro_custo"], x["agente"], x["marcas"]) == (
        "Celular, Insumos",
        "Alibaba, zeca",
        [],
    )
    # E nenhuma outra área a vê.
    r = await client.get("/api/pricing/resumo", params={"area": "marketing"})
    assert r.json()["linhas"] == []
    await db.execute(delete(PricingTarefaResumo))
    await db.commit()

    # Excluir pela lixeira das marcadas.
    r = await client.post("/api/pricing/tarefas/excluir-varios", json={"ids": [contas["id"]]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [contas["id"]]
    assert await _tarefas(area="contas") == []


@pytest.mark.asyncio
async def test_so_o_administrador_ve_o_gerente_da_contas(
    client: AsyncClient, auth_as, cenario, cadastros, db: AsyncSession
):
    c = cenario
    auth_as(c["admin"])
    contas = (await client.post("/api/pricing/tarefas", json=_contas())).json()
    tudo = _pessoa(
        "financeiro",
        permissions={
            "faturas": TUDO,
            "valuation": TUDO,
            "tabela_precos_tarefas": TUDO,
            "tabela_precos": TUDO,
            "marketing_criativos": TUDO,
            "conciliacao": TUDO,
        },
    )
    nada = _pessoa("nada")
    db.add_all([tudo, nada])
    await db.commit()
    gerente = (
        ("/api/pricing/tarefas", {"area": "contas"}),
        ("/api/pricing/tarefas/opcoes", {"area": "contas"}),
        ("/api/pricing/resumo", {"area": "contas"}),
    )
    # M-1099 (18/12/2026): a lista do Parceiro é de quem vê a Pagar OU a Receber (as rotas antigas
    # e a nova, tests/test_financeiro_contas_grupos_m973.py); sem nenhuma, o 403 cita a Pagar.
    cadastro = (
        ("/api/financeiro/agentes/fornecedor", "financeiro_pagar"),
        ("/api/financeiro/agentes/cliente", "financeiro_pagar"),
        ("/api/financeiro/parceiros", "financeiro_pagar"),
    )
    leituras = (*gerente, *((caminho, {}) for caminho, _ in cadastro))
    for quem in (tudo, nada, c["londres"], c["so_tabela"]):
        auth_as(quem)
        for caminho, params in gerente:
            r = await client.get(caminho, params=params)
            assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY), (quem.name, caminho)
        for caminho, chave in cadastro:
            r = await client.get(caminho)
            esperado = {"code": "forbidden", "resource": chave, "action": "view"}
            assert (r.status_code, r.json()["detail"]) == (403, esperado), (quem.name, caminho)
        r = await client.post("/api/pricing/tarefas", json=_contas())
        assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY)
        r = await client.patch(f"/api/pricing/tarefas/{contas['id']}", json={"tarefa": "x"})
        assert r.status_code == 403
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. Quem tem tudo também leva o 403
    # nas outras áreas (até 12/12 lia a Marketing e a Vendas: a regra era só da Contas).
    auth_as(tudo)
    r = await client.get("/api/pricing/tarefas", params={"area": "marketing"})
    assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY)
    r = await client.get("/api/pricing/tarefas")
    assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY)
    # O administrador lê tudo.
    auth_as(c["admin"])
    for caminho, params in leituras:
        r = await client.get(caminho, params=params)
        assert r.status_code == 200, (caminho, r.text)
    r = await client.get("/api/pricing/tarefas", params={"area": "contas"})
    assert [t["id"] for t in r.json()] == [contas["id"]]


# ------------------------------------------------------------------ o disparo


async def _tarefa_contas(db: AsyncSession, **kw: Any) -> PricingTarefa:
    t = PricingTarefa(
        area="contas",
        segment_id=kw.pop("segment_id", None),
        plataformas=kw.pop("plataformas", []),
        conta_ids=kw.pop("conta_ids", []),
        tarefa=kw.pop("texto", TEXTO),
        vezes_por_dia=1,
        fim_de_semana=False,
        cobranca_tipo=kw.pop("cobranca_tipo", "nenhuma"),
        criado_em=sp(30, 8, mes=11),
        **kw,
    )
    db.add(t)
    await db.commit()
    return t


async def _cadastros_do_disparo(db: AsyncSession) -> dict[str, Any]:
    centros = {n: CentroCusto(nome=n) for n in ("Insumos", "Brinquedos")}
    agentes = {
        "hostinguer": FinanceiroAgente(papel="fornecedor", nome="hostinguer"),
        "Alibaba": FinanceiroAgente(papel="fornecedor", nome="Alibaba"),
        "Loja Teste": FinanceiroAgente(papel="cliente", nome="Loja Teste"),
    }
    db.add_all([*centros.values(), *agentes.values()])
    await db.commit()
    return {
        "centros": {n: x.id for n, x in centros.items()},
        "agentes": {n: x.id for n, x in agentes.items()},
    }


def _com_agente() -> list[tuple[str, str]]:
    """(destino, texto) dos envios da Contas (os que têm a linha "Agente: ")."""
    return [(d, t) for _, t, ds in _Threema.envios for d in ds if "\nAgente: " in t]


@pytest.mark.asyncio
async def test_a_contas_cobra_e_informa_o_usuario_sem_linha_no_resumo(db: AsyncSession, c):
    b = await _cadastros_do_disparo(db)
    t = await _tarefa_contas(
        db,
        centro_custo_ids=[b["centros"]["Insumos"], b["centros"]["Brinquedos"]],
        agente_tipo="todos",  # M-1099: o CHECK só aceita "todos"
        agente_ids=[b["agentes"]["hostinguer"], b["agentes"]["Alibaba"]],
        cobranca_tipo="usuario",
        cobranca_usuario_id=c["londres"].id,
        informativo_tipo="usuario",
        informativo_usuario_id=c["israel"].id,
    )
    # Sem centro e "Todos": só a linha do Agente. O mesmo usuário na cobrança e no informativo:
    # uma mensagem só (o "não repetir").
    sem_centro = await _tarefa_contas(
        db,
        texto="Pagar o aluguel",
        cobranca_tipo="usuario",
        cobranca_usuario_id=c["marrocos"].id,
        informativo_tipo="usuario",
        informativo_usuario_id=c["marrocos"].id,
    )
    # Uma tarefa da Vendas na mesma passada: a da Contas não a derruba nem se mistura.
    await _tarefa(db, c)
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["disparadas"], out["cobradas"], out["informativos"], out["falhas"]) == (3, 3, 1, 0)
    linhas_contas = "\n\nCentro de custo: Brinquedos, Insumos\nAgente: Alibaba, hostinguer"
    assert sorted(_com_agente()) == sorted(
        [
            ("LONDRE01", CORPO_DA_MENSAGEM + linhas_contas),
            ("ISRAEL01", f"{INFO}\n{CORPO_DA_MENSAGEM}{linhas_contas}"),
            ("MARROC01", "Tarefa: Pagar o aluguel\n\nAgente: Todos"),
        ]
    )
    # NADA no Resumo da Contas (só a cobrança da Vendas grava), nem sino.
    linhas = await _linhas(db)
    assert {r.area for r in linhas.values()} == {"vendas"}
    assert not {r.tarefa_id for r in linhas.values()} & {t.id, sem_centro.id}
    assert not [a for a in await _alertas(db, AlertType.GENERIC) if str(t.id) in a.dedupe_key]
    # Mesmo horário de novo: nada.
    assert (await disparo.disparar(sp(1, 9, 6)))["disparadas"] == 0


@pytest.mark.asyncio
async def test_a_contas_desligada_nao_manda_nada(db: AsyncSession, c):
    await semeado(db, K.TABELA_PRECOS_TAREFA, ativo=False)
    await _tarefa_contas(
        db,
        cobranca_tipo="usuario",
        cobranca_usuario_id=c["londres"].id,
        informativo_tipo="usuario",
        informativo_usuario_id=c["israel"].id,
    )
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["disparadas"], out["desligadas"], out["cobradas"], out["informativos"]) == (
        1,
        1,
        0,
        0,
    )
    assert _Threema.envios == []
    assert await _linhas(db) == {}
    assert await _alertas(db) == []


@pytest.mark.asyncio
async def test_a_contas_nunca_cobra_a_equipe(db: AsyncSession, c):
    """Equipe e "Direto na plataforma" gravados numa tarefa da Contas (o CHECK desligado só aqui,
    como um banco mexido à mão): o disparo ignora; nada vai à equipe de vendas, nada no Resumo."""
    tabela = f'"{Base.metadata.schema}".pricing_tarefas'
    await db.execute(
        text(f"ALTER TABLE {tabela} DROP CONSTRAINT ck_pricing_tarefas_contas_observacao")
    )
    await db.commit()
    try:
        forcadas = [
            await _tarefa_contas(
                db,
                segment_id=c["celular"].id,
                plataformas=["amazon"],
                conta_ids=[c["contas"][n].id for n in CINCO],
                cobranca_tipo=tipo,
                informativo_tipo="equipe",
            )
            for tipo in ("equipe", "plataforma")
        ]
        out = await disparo.disparar(sp(1, 9, 1))
        assert (out["disparadas"], out["cobradas"], out["plataforma"], out["informativos"]) == (
            2,
            0,
            0,
            0,
        )
        assert _Threema.envios == []
        assert await _linhas(db) == {}
        assert await _alertas(db) == []
        # A função da Contas, chamada direto com a tarefa montada: o mesmo.
        sai = {"desligadas": 0, "cobradas": 0, "informativos": 0, "falhas": 0}

        async def _ligado() -> bool:
            return True

        for t in forcadas:
            await disparo._disparar_da_contas(disparo.TarefaDoDisparo.de(t), sp(2, 9), sai, _ligado)
        assert sai == {"desligadas": 0, "cobradas": 0, "informativos": 0, "falhas": 0}
        assert _Threema.envios == []
    finally:
        await db.rollback()
        await db.execute(text(f"DELETE FROM {tabela} WHERE area = 'contas'"))
        await db.execute(
            text(
                f"ALTER TABLE {tabela} ADD CONSTRAINT ck_pricing_tarefas_contas_observacao "
                f"CHECK ({CONTAS_OBSERVACAO})"
            )
        )
        await db.commit()


@pytest.mark.asyncio
async def test_o_agente_que_saiu_nunca_vira_todos(
    client: AsyncClient, auth_as, db: AsyncSession, c
):
    b = await _cadastros_do_disparo(db)
    loja = b["agentes"]["Loja Teste"]
    sumiu = uuid.uuid4()
    so_o_que_sumiu = await _tarefa_contas(
        db,
        texto="Cobrar o cliente",
        agente_tipo="todos",  # M-1099: o CHECK só aceita "todos"
        agente_ids=[sumiu],
        cobranca_tipo="usuario",
        cobranca_usuario_id=c["londres"].id,
    )
    await _tarefa_contas(
        db,
        texto="Cobrar os dois",
        agente_tipo="todos",  # M-1099: o CHECK só aceita "todos"
        agente_ids=[sumiu, loja],
        cobranca_tipo="usuario",
        cobranca_usuario_id=c["israel"].id,
    )
    out = await disparo.disparar(sp(1, 9, 1))
    assert out["cobradas"] == 2
    assert sorted(_com_agente()) == [
        ("ISRAEL01", "Tarefa: Cobrar os dois\n\nAgente: Loja Teste, (agente excluído)"),
        ("LONDRE01", "Tarefa: Cobrar o cliente\n\nAgente: (agente excluído)"),
    ]
    # A tela recebe o id gravado (e nenhum nome): ela escreve "(agente excluído)", nunca "Clientes".
    auth_as(c["admin"])
    r = await client.get("/api/pricing/tarefas", params={"area": "contas"})
    x = next(y for y in r.json() if y["id"] == str(so_o_que_sumiu.id))
    assert (x["agente_tipo"], x["agente_ids"], x["agentes"]) == ("todos", [str(sumiu)], [])


@pytest.mark.asyncio
async def test_a_cobranca_da_contas_que_nao_chega_vai_ao_sino(db: AsyncSession, c):
    t = await _tarefa_contas(db, cobranca_tipo="usuario", cobranca_usuario_id=c["sem_threema"].id)
    sem_usuario = await _tarefa_contas(
        db, texto="Outra", cobranca_tipo="usuario", cobranca_usuario_id=None
    )
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["cobradas"], out["falhas"]) == (2, 0)
    assert _Threema.envios == []
    sinos = {
        a.payload["tarefa_id"]: a
        for a in await _alertas(db, AlertType.GENERIC)
        if a.dedupe_key.startswith("precos_tarefa_cobranca:")
    }
    assert set(sinos) == {str(t.id), str(sem_usuario.id)}
    for a in sinos.values():
        assert a.payload["link"] == LINK and a.payload["cobranca"] is True
        assert a.title.startswith("Threema: cobrança de ")
    assert "paris sem Threema" in sinos[str(t.id)].message
    assert "sem usuário da cobrança" in sinos[str(sem_usuario.id)].message
    assert "Agente: Todos" in sinos[str(t.id)].message
    assert await _linhas(db) == {}


# ------------------------------------------------------------------ os cadastros


@pytest.mark.asyncio
async def test_cadastro_nao_exclui_o_agente_nem_o_centro_marcados(
    client: AsyncClient, auth_as, cenario, cadastros, db: AsyncSession
):
    c, b = cenario, cadastros
    auth_as(c["admin"])
    insumos = await _insumos(client)
    forn = b["agentes"]["hostinguer"]
    cli = b["agentes"]["zeca"]
    t = (
        await client.post(
            "/api/pricing/tarefas",
            json=_contas(centro_custo_ids=[insumos], agente_ids=[str(forn), str(cli)]),
        )
    ).json()
    # O fornecedor marcado: 409 com o texto das tarefas.
    r = await client.delete(f"/api/financeiro/agentes/fornecedor/{forn}")
    assert (r.status_code, r.json()["detail"]) == (
        409,
        {"code": "em_uso", "mensagem": "Em uso em 1 tarefa da Contas › Gerente."},
    )
    # Com uma conta também: os dois.
    db.add(FinanceiroConta(tipo="receber", agente_id=cli, vencimento=date(2027, 1, 1)))
    await db.commit()
    r = await client.delete(f"/api/financeiro/agentes/cliente/{cli}")
    assert (r.status_code, r.json()["detail"]["mensagem"]) == (
        409,
        "Em uso em 1 conta e 1 tarefa da Contas › Gerente.",
    )
    r = await client.post(
        "/api/financeiro/agentes/fornecedor/excluir-varios",
        json={"ids": [str(forn), str(b["agentes"]["Alibaba"])], "so_conferir": True},
    )
    assert r.json()["detalhes"] == {
        str(forn): "em uso em 1 tarefa da Contas › Gerente",
        str(b["agentes"]["Alibaba"]): "sem uso",
    }
    # O centro marcado: 409 com o texto das tarefas.
    r = await client.delete(f"/api/centros-custo/{insumos}")
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "centro_em_uso"
    assert r.json()["detail"]["mensagem"] == (
        "“Insumos” está em uso: 1 tarefa da Contas › Gerente. Só dá para excluir um centro de "
        "custo que ninguém usa."
    )
    uso = (await client.get(f"/api/centros-custo/{insumos}/uso")).json()
    assert uso["bloqueia"] is True
    # A lixeira de vários também recusa (a corrida, com a tarefa gravando na mesma hora, está em
    # test_a_lixeira_de_varios_centros_espera_a_tarefa_que_esta_gravando).
    r = await client.post("/api/centros-custo/excluir-varios", json={"ids": [insumos]})
    assert r.status_code == 200
    assert r.json()["excluidos"] == []
    assert [x["id"] for x in r.json()["recusados"]] == [insumos]
    # Sem a tarefa, como antes: o fornecedor e o centro saem.
    assert (await client.delete(f"/api/pricing/tarefas/{t['id']}")).status_code == 204
    assert (await client.delete(f"/api/financeiro/agentes/fornecedor/{forn}")).status_code == 204
    assert (await client.delete(f"/api/centros-custo/{insumos}")).status_code == 204
    # O cliente ainda tem a conta (a M-727, igual).
    r = await client.delete(f"/api/financeiro/agentes/cliente/{cli}")
    assert (r.status_code, r.json()["detail"]["mensagem"]) == (409, "Em uso em 1 conta.")


@pytest.mark.asyncio
async def test_o_desfazer_da_carga_nao_tira_o_agente_marcado_numa_tarefa(db: AsyncSession):
    """O --desfazer da carga do Financeiro (M-726/M-727): o cadastro da carga marcado numa tarefa da
    Contas › Gerente fica, com o texto das tarefas (nunca "em uso em N conta(s)"), e o DELETE do
    desfazer confere de novo na hora (a tarefa gravada depois do plano também segura)."""
    from app.services import financeiro_carga as carga

    marcado = FinanceiroAgente(papel="fornecedor", nome="Marcado", origem=carga.ORIGEM_CARGA)
    depois = FinanceiroAgente(papel="fornecedor", nome="Depois", origem=carga.ORIGEM_CARGA)
    livre = FinanceiroAgente(papel="fornecedor", nome="Livre", origem=carga.ORIGEM_CARGA)
    db.add_all([marcado, depois, livre])
    await db.commit()
    await _tarefa_contas(db, agente_tipo="todos", agente_ids=[marcado.id])
    plano = await carga.planejar_desfazer(db)
    assert plano.ficam == [("fornecedor", "Marcado", "em uso em 1 tarefa da Contas › Gerente")]
    assert sorted(plano.sair) == [("fornecedor", "Depois"), ("fornecedor", "Livre")]
    # Entre o plano e o "sim": alguém marca o "Depois" numa tarefa da Contas.
    await _tarefa_contas(db, texto="Outra", agente_tipo="todos", agente_ids=[depois.id])
    assert await carga.desfazer(db, plano) == (0, 1)
    await db.commit()
    nomes = sorted((await db.scalars(select(FinanceiroAgente.nome))).all())
    assert nomes == ["Depois", "Marcado"]


@pytest.mark.asyncio
async def test_a_lixeira_de_varios_centros_espera_a_tarefa_que_esta_gravando(
    db: AsyncSession, client: AsyncClient, auth_as, make_user
):
    """Corrida: uma tarefa da Contas com o centro está sendo gravada (o centro travado com FOR KEY
    SHARE, a tarefa ainda sem commit) e alguém exclui o centro pela lixeira de vários. O lote trava
    o centro (FOR UPDATE) ANTES de contar os usos: espera a gravação terminar e então vê a tarefa
    (recusado), em vez de contar 0 e apagar o centro que a tarefa acabou de marcar."""
    from tests.test_financeiro_contas_concorrencia import esperar_fila

    centro = CentroCusto(nome="Insumos corrida")
    db.add(centro)
    await db.commit()
    cid = centro.id
    auth_as(await make_user(role=UserRole.ADMIN))
    # A gravação da tarefa, no meio (como _aplicar_centros_e_agentes faz antes do commit).
    await db.execute(
        select(CentroCusto.id)
        .where(CentroCusto.id == cid)
        .with_for_update(read=True, key_share=True)  # FOR KEY SHARE, o _TRAVA_LEVE
    )
    db.add(
        PricingTarefa(
            area="contas",
            centro_custo_ids=[cid],
            plataformas=[],
            conta_ids=[],
            tarefa=TEXTO,
            vezes_por_dia=1,
            fim_de_semana=False,
            cobranca_tipo="nenhuma",
        )
    )
    await db.flush()
    lote = None
    try:
        lote = asyncio.create_task(
            client.post("/api/centros-custo/excluir-varios", json={"ids": [str(cid)]})
        )
        await esperar_fila(db, 1)
    finally:
        await db.commit()
        r = await lote if lote is not None else None
    assert r is not None and r.status_code == 200
    assert r.json()["excluidos"] == []
    assert [x["id"] for x in r.json()["recusados"]] == [str(cid)]
    db.expire_all()
    assert await db.get(CentroCusto, cid) is not None, "o centro marcado fica"


@pytest.mark.asyncio
async def test_o_desfazer_da_carga_espera_a_tarefa_que_esta_gravando(db: AsyncSession):
    """Corrida: uma tarefa da Contas marcando um cadastro da carga está sendo gravada (o cadastro
    travado com FOR KEY SHARE, a tarefa ainda sem commit) e o --desfazer --gravar roda nessa hora.
    O desfazer trava os cadastros antes do DELETE: espera a gravação e então vê a tarefa (o
    cadastro fica), em vez de conferir a foto de antes e apagar o marcado."""
    from app import db as app_db
    from app.services import financeiro_carga as carga
    from tests.test_financeiro_contas_concorrencia import esperar_fila

    x = FinanceiroAgente(papel="fornecedor", nome="Marcado agora", origem=carga.ORIGEM_CARGA)
    db.add(x)
    await db.commit()
    xid = x.id

    async def rodar_o_desfazer() -> tuple[tuple[int, int], list[tuple[str, str]]]:
        async with app_db.SessionLocal() as s:
            plano = await carga.planejar_desfazer(s)
            feito = await carga.desfazer(s, plano)
            await s.commit()
            return feito, plano.sair

    # A gravação da tarefa, no meio (como _aplicar_centros_e_agentes faz antes do commit).
    await db.execute(
        select(FinanceiroAgente.id)
        .where(FinanceiroAgente.id == xid)
        .with_for_update(read=True, key_share=True)  # FOR KEY SHARE, o _TRAVA_LEVE
    )
    db.add(
        PricingTarefa(
            area="contas",
            agente_tipo="todos",  # M-1099: o CHECK só aceita "todos"
            agente_ids=[xid],
            plataformas=[],
            conta_ids=[],
            tarefa=TEXTO,
            vezes_por_dia=1,
            fim_de_semana=False,
            cobranca_tipo="nenhuma",
        )
    )
    await db.flush()
    tarefa = None
    try:
        tarefa = asyncio.create_task(rodar_o_desfazer())
        await esperar_fila(db, 1)
    finally:
        await db.commit()
        out = await tarefa if tarefa is not None else None
    assert out is not None
    feito, sair = out
    assert sair == [("fornecedor", "Marcado agora")], "o plano (foto de antes) ainda o listava"
    assert feito == (0, 0), "mas o DELETE viu a tarefa e o deixou"
    db.expire_all()
    assert await db.get(FinanceiroAgente, xid) is not None
