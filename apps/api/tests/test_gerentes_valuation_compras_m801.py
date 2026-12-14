"""M-801 (11/12/2026): as áreas 'valuation' e 'compras' do Gerente (a base do Gerente da Financeiro
› Valuation, M-802, e do da Compras, M-803).

Pedido do dono: Gerente (Tarefas e Resumo) também na Valuation e na Compras. As tarefas das duas
funcionam como as da Contas, sem centro de custo: sem o centro da Vendas, plataforma e conta, sem
marcas e redes (da Marketing) e sem o centro do cadastro e o Agente (que seguem só da Contas: o
CHECK `so_na_contas` não muda); a cobrança é Nenhuma ou um usuário, o Informativo Nenhum ou um
usuário, e nada grava no Resumo. Quem vê: a Valuation é só do administrador (403
{"code": "admin_only"}, como a Contas); a Compras, até 12/12, quem tinha o ver de `importacao`.
M-823 (Eduardo 12/12/2026): o Gerente é só do administrador, também na Compras (403
{"code": "admin_only"} para quem tem o ver de `importacao`). Incluir, editar e excluir: só o
administrador.

Aqui: a 0625 (uma ponta só, depois da 0620; os 3 CHECKs aceitam as áreas novas; desce e sobe); a
regra e o link de cada área; o Incluir e a edição (o que as áreas recusam); a lista e o Resumo
próprios; quem lê e quem leva 403; o disparo (só "Tarefa: …", sem linha no Resumo; a falha vai ao
sino com o link do Gerente da tela).
"""

# ruff: noqa: S608, F811
from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import nomes
from app.models import AlertType, Base, CentroCusto, Marca, PricingTarefa, UserRole
from app.models.financeiro_contas import FinanceiroAgente
from app.models.pricing_tarefa import (
    AREA_COMPRAS,
    AREA_VALUATION,
    AREAS,
    AREAS_COMO_CONTAS,
    AREAS_SEM_CENTRO,
)
from app.services import gerentes
from app.services import precos_tarefas_disparo as disparo
from tests.test_precos_tarefas import VER, _pessoa, cenario  # noqa: F401
from tests.test_precos_tarefas_disparo import (  # noqa: F401 — fixtures (o falso é autouse)
    _alertas,
    _linhas,
    _tarefa,
    _Threema,
    c,
    sp,
    threema_falso,
)

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0625_pricing_tarefas_valuation_compras.py"
REVISAO = "0625_pricing_tarefas_valuation_compras"
ADMIN_ONLY = {"code": "admin_only"}
TUDO = {"view": True, "edit": True, "delete": True}
LINK_VALUATION = "/financeiro/valuation?tab=gerente&gerente=resumo"
LINK_COMPRAS = "/importacao?cat=gerente&gerente=resumo"
TEXTO = "Conferir o valuation 1.estoque 2.a receber"
CORPO_DA_MENSAGEM = "Tarefa: Conferir o valuation\n1. estoque\n2. a receber"
INFO = "Informativo, sem cobrança"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0625", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ a migration 0625


def test_0625_uma_ponta_so_depois_da_0620_com_as_listas_do_model():
    mod = _carregar()
    assert mod.revision == REVISAO
    assert mod.down_revision == "0620_marketing_tipos_insumos"
    # M-825 (0632): o Jurídico vem depois; a 0625 tem as listas dela (fixas) e o model, as da 0632
    # e (M-830, 0638) a Chamados.
    assert mod.AREAS == AREAS[:9] and AREAS[9:] == ("juridico", "chamados")
    assert mod.SEM_CENTRO == AREAS_SEM_CENTRO[:4] == ("marketing", "contas", "valuation", "compras")
    assert AREAS_COMO_CONTAS[:3] == ("contas", "valuation", "compras")
    # O texto dos CHECKs da 0625 é o de antes da 0632 (o model, que hoje é o da 0632, é conferido em
    # test_gerentes_juridico_m825).
    spec = importlib.util.spec_from_file_location(
        "migration_0632", _RAIZ / "alembic" / "versions" / "0632_pricing_tarefas_juridico.py"
    )
    m0632 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m0632)
    checks = {nome: expr for _t, nome, expr in mod.CHECKS}
    assert checks == {nome: expr for _t, nome, expr in m0632.CHECKS_ANTES}
    assert checks["ck_pricing_tarefas_resumo_area"] == checks["ck_pricing_tarefas_area"]
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    pontas = roteiro.get_heads()
    assert len(pontas) == 1, pontas
    corrente = {r.revision for r in roteiro.walk_revisions("base", pontas[0])}
    assert {
        REVISAO,
        "0620_marketing_tipos_insumos",
        "0612_pricing_tarefas_contas",
        "0609_pricing_tarefas_marketing",
        "0608_pricing_tarefas_area",
    } <= corrente


@pytest.mark.asyncio
async def test_0625_aceita_as_areas_novas_sem_centro_desce_e_sobe(db: AsyncSession, capsys):
    mod = _carregar()
    rascunho = f"{Base.metadata.schema}_m0625"
    tarefas = f'"{rascunho}".pricing_tarefas'
    resumo = f'"{rascunho}".pricing_tarefas_resumo'
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # Só o que a 0625 toca, com os CHECKs de antes (os da 0608 e da 0609).
    antes = "('vendas', 'estoque', 'marketing', 'conciliacao', 'pedidos', 'contas', 'atendimento')"
    await db.execute(
        text(
            f"CREATE TABLE {tarefas} (id uuid PRIMARY KEY, segment_id uuid, "
            "area text NOT NULL DEFAULT 'vendas', "
            f"CONSTRAINT ck_pricing_tarefas_area CHECK (area IN {antes}), "
            "CONSTRAINT ck_pricing_tarefas_centro CHECK "
            "(segment_id IS NOT NULL OR area IN ('marketing', 'contas')))"
        )
    )
    await db.execute(
        text(
            f"CREATE TABLE {resumo} (id uuid PRIMARY KEY, tarefa_id uuid, "
            "area text NOT NULL DEFAULT 'vendas', "
            f"CONSTRAINT ck_pricing_tarefas_resumo_area CHECK (area IN {antes}))"
        )
    )
    centro = uuid.uuid4()
    await db.execute(
        text(f"INSERT INTO {tarefas} (id, segment_id) VALUES (:i, :s)"),
        {"i": uuid.uuid4(), "s": centro},
    )
    await db.execute(
        text(f"INSERT INTO {tarefas} (id, area) VALUES (:i, 'contas')"), {"i": uuid.uuid4()}
    )
    await db.execute(text(f"INSERT INTO {resumo} (id) VALUES (:i)"), {"i": uuid.uuid4()})
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    async def _passo(passo: str) -> None:
        conn = await db.connection()
        await conn.run_sync(_rodar, passo)
        await db.commit()

    async def _gravar(tabela: str, **kw: Any) -> None:
        campos = {"id": uuid.uuid4(), **kw}
        nomes_ = ", ".join(campos)
        valores = ", ".join(f":{k}" for k in campos)
        await db.execute(text(f"INSERT INTO {tabela} ({nomes_}) VALUES ({valores})"), campos)
        await db.commit()

    async def _recusa(tabela: str, **kw: Any) -> None:
        with pytest.raises(IntegrityError):
            await _gravar(tabela, **kw)
        await db.rollback()

    async def _total(tabela: str) -> int:
        return (await db.execute(text(f"SELECT count(*) FROM {tabela}"))).scalar_one()

    # Antes: as áreas novas são recusadas.
    await _recusa(tarefas, area="valuation")
    await _recusa(resumo, area="compras")
    mod.SCHEMA = rascunho
    try:
        await _passo("upgrade")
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
            "ck_pricing_tarefas_area": True,
            "ck_pricing_tarefas_centro": True,
            "ck_pricing_tarefas_resumo_area": True,
        }
        # Nada mudou nos dados.
        assert (await _total(tarefas), await _total(resumo)) == (2, 1)
        # As áreas novas, sem centro; as de antes, como antes.
        await _gravar(tarefas, area="valuation")
        await _gravar(tarefas, area="compras", segment_id=None)
        await _gravar(resumo, area="valuation")
        await _gravar(resumo, area="compras")
        await _gravar(tarefas, area="marketing")
        await _gravar(tarefas, area="contas")
        await _recusa(tarefas, area="vendas")
        await _recusa(tarefas, area="estoque")
        await _recusa(tarefas, area="xyz", segment_id=centro)
        await _recusa(resumo, area="xyz")

        await _passo("downgrade")
        assert (
            "[0625] saíram 2 tarefa(s) e 2 linha(s) do Resumo da Valuation e da Compras"
            in capsys.readouterr().out
        )
        assert (await _total(tarefas), await _total(resumo)) == (4, 1)
        await _recusa(tarefas, area="valuation")
        await _recusa(resumo, area="compras")
        await _gravar(tarefas, area="contas")

        await _passo("upgrade")
        await _gravar(tarefas, area="compras")
        await _recusa(tarefas, area="vendas")
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


@pytest.mark.asyncio
async def test_o_banco_aceita_as_areas_novas_sem_centro(db: AsyncSession, cenario):
    def _t(area: str, **kw: Any) -> PricingTarefa:
        return PricingTarefa(area=area, tarefa="x", vezes_por_dia=1, cobranca_tipo="nenhuma", **kw)

    db.add_all([_t("valuation"), _t("compras")])
    await db.commit()
    # O centro do cadastro e o Agente seguem só da Contas (o CHECK `so_na_contas`).
    t = _t("valuation")
    t.agente_tipo = "cliente"
    db.add(t)
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
    t = _t("compras")
    t.centro_custo_ids = [uuid.uuid4()]
    db.add(t)
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()


# ------------------------------------------------------------------ a regra da área


def test_as_regras_e_os_links_das_areas_novas():
    assert (AREA_VALUATION, AREA_COMPRAS) == ("valuation", "compras")
    for area in ("valuation", "compras"):
        assert area in gerentes.AREAS_COM_TELA
        assert gerentes.validar_area(area) == area
    valuation = gerentes.REGRAS["valuation"]
    compras = gerentes.REGRAS["compras"]
    assert (valuation.nome, valuation.so_administrador, valuation.aviso_so_quem_ve) == (
        "Valuation",
        True,
        False,
    )
    assert (compras.nome, compras.so_administrador, compras.aviso_so_quem_ve) == (
        "Compras",
        False,
        False,
    )
    assert (compras.recurso_tarefas, compras.recurso_resumo) == ("importacao", "importacao")
    assert gerentes.link_do_resumo("valuation") == LINK_VALUATION
    assert gerentes.link_do_resumo("compras") == LINK_COMPRAS
    assert disparo.link_do_resumo(None, "valuation") == LINK_VALUATION
    assert disparo.link_do_resumo("celular", "compras") == LINK_COMPRAS
    assert gerentes.no_aviso("valuation") == "Valuation › Gerente · "
    assert gerentes.no_aviso("compras") == "Compras › Gerente · "
    assert nomes.GERENTE_DAS_AREAS["valuation"] == "Valuation"
    assert nomes.GERENTE_DAS_AREAS["compras"] == "Compras"
    assert nomes.tela_da_pagina("/gerente?area=compras") == "Compras › Gerente"

    admin = _pessoa("admin", role=UserRole.ADMIN)
    financeiro = _pessoa(
        "financeiro",
        permissions={"financeiro_valuation": TUDO, "valuation": TUDO, "importacao": TUDO},
    )
    so_compras = _pessoa("compras", permissions={"importacao": VER})
    nada = _pessoa("nada")
    # A Valuation: só o administrador (403 admin_only para quem não é, mesmo com as permissões).
    for quem in (financeiro, so_compras, nada):
        for oque in ("tarefas", "resumo"):
            assert not gerentes.pode_ver(quem, "valuation", oque)
            with pytest.raises(HTTPException) as e:
                gerentes.exigir(quem, "valuation", oque)
            assert (e.value.status_code, e.value.detail) == (403, ADMIN_ONLY)
        assert "valuation" not in gerentes.areas_do_resumo(quem)
    # A Compras: a regra da tela é quem tem o ver de `importacao`. M-823 (Eduardo 12/12/2026): o
    # Gerente é só do administrador — quem tem o ver de `importacao` não lê mais (até 12/12 lia), e
    # o 403 é o da Contas (até 12/12, com o recurso `importacao`).
    for quem in (financeiro, so_compras):
        assert compras.tarefas(quem) and compras.resumo(quem)
        for oque in ("tarefas", "resumo"):
            assert not gerentes.pode_ver(quem, "compras", oque)
            with pytest.raises(HTTPException) as e:
                gerentes.exigir(quem, "compras", oque)
            assert (e.value.status_code, e.value.detail) == (403, ADMIN_ONLY)
        assert gerentes.areas_do_resumo(quem) == []
    with pytest.raises(HTTPException) as e:
        gerentes.exigir(nada, "compras", "tarefas")
    assert (e.value.status_code, e.value.detail) == (403, ADMIN_ONLY)
    for area in ("valuation", "compras"):
        assert gerentes.pode_ver(admin, area, "tarefas") and gerentes.pode_ver(
            admin, area, "resumo"
        )


# ------------------------------------------------------------------ as rotas


def _da_area(area: str, **kw: Any) -> dict[str, Any]:
    """O corpo do Incluir da Valuation/Compras (o da tela: sem centro, plataforma e conta)."""
    corpo: dict[str, Any] = {
        "area": area,
        "tarefa": TEXTO,
        "vezes_por_dia": 1,
        "fim_de_semana": False,
        "cobranca_tipo": "nenhuma",
        "informativo_tipo": "nenhum",
        "dia_da_semana": None,
    }
    corpo.update(kw)
    return corpo


@pytest.mark.asyncio
async def test_incluir_e_editar_na_valuation_e_na_compras(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    c = cenario
    auth_as(c["admin"])
    marca = Marca(nome="Poofy", slug="poofy-m801", ativo=True)
    centro = CentroCusto(nome="Insumos")
    agente = FinanceiroAgente(papel="fornecedor", nome="Alibaba")
    db.add_all([marca, centro, agente])
    await db.commit()
    for area in ("valuation", "compras"):
        # O padrão: sem centro, Nenhuma e Nenhum.
        r = await client.post("/api/pricing/tarefas", json=_da_area(area))
        assert r.status_code == 201, r.text
        t = r.json()
        assert t["area"] == area
        assert (t["segment_id"], t["segment_ids"], t["plataformas"], t["contas"]) == (
            None,
            [],
            [],
            [],
        )
        assert (t["cobranca_tipo"], t["informativo_tipo"]) == ("nenhuma", "nenhum")
        assert (t["marcas"], t["redes"], t["centros_custo"], t["agentes"]) == ([], [], [], [])
        # Cobrança e Informativo por usuário.
        r = await client.post(
            "/api/pricing/tarefas",
            json=_da_area(
                area,
                cobranca_tipo="usuario",
                cobranca_usuario_id=str(c["londres"].id),
                informativo_tipo="usuario",
                informativo_usuario_id=str(c["israel"].id),
            ),
        )
        assert r.status_code == 201, r.text
        assert (r.json()["cobranca_usuario"]["id"], r.json()["informativo_usuario_id"]) == (
            str(c["londres"].id),
            str(c["israel"].id),
        )
        # O que a área não tem: 422 com a frase curta.
        recusas = (
            ({"segment_id": str(c["celular"].id)}, "Esta área não tem centro de custo"),
            ({"plataformas": ["amazon"]}, "Esta área não tem centro de custo"),
            ({"cobranca_tipo": "equipe"}, "Nesta área, a cobrança é Nenhuma ou um usuário."),
            ({"cobranca_tipo": "plataforma"}, "Nesta área, a cobrança é Nenhuma ou um usuário."),
            ({"informativo_tipo": "equipe"}, "Informativo: Nenhum ou um usuário."),
            ({"marca_ids": [str(marca.id)]}, None),
            ({"redes": ["instagram"]}, None),
            ({"centro_custo_ids": [str(centro.id)]}, "Centro de custo e Agente: só na Contas."),
            ({"agente_ids": [str(agente.id)]}, "Centro de custo e Agente: só na Contas."),
            ({"agente_tipo": "cliente"}, "Centro de custo e Agente: só na Contas."),
        )
        for extra, frase in recusas:
            r = await client.post("/api/pricing/tarefas", json=_da_area(area, **extra))
            assert r.status_code == 422, (area, extra, r.text)
            if frase:
                assert r.json()["detail"].startswith(frase), (area, extra, r.json())
        # A edição: a cobrança passa a um usuário e volta a Nenhuma; a equipe é recusada.
        r = await client.patch(
            f"/api/pricing/tarefas/{t['id']}",
            json={"cobranca_tipo": "usuario", "cobranca_usuario_id": str(c["marrocos"].id)},
        )
        assert r.status_code == 200, r.text
        assert r.json()["cobranca_tipo"] == "usuario"
        r = await client.patch(f"/api/pricing/tarefas/{t['id']}", json={"cobranca_tipo": "equipe"})
        assert r.status_code == 422
        r = await client.patch(
            f"/api/pricing/tarefas/{t['id']}", json={"cobranca_tipo": "nenhuma", "area": "vendas"}
        )
        assert r.status_code == 200
        assert (r.json()["cobranca_tipo"], r.json()["area"]) == ("nenhuma", area)
    # Cada lista é própria (e a da Vendas não as mostra).
    for area in ("valuation", "compras"):
        r = await client.get("/api/pricing/tarefas", params={"area": area})
        assert r.status_code == 200
        assert {x["area"] for x in r.json()} == {area} and len(r.json()) == 2
    r = await client.get("/api/pricing/tarefas")
    assert not [x for x in r.json() if x["area"] != "vendas"]
    # As opções: sem centros, plataformas, contas, marcas, redes e agentes; os usuários do menu.
    r = await client.get("/api/pricing/tarefas/opcoes", params={"area": "compras"})
    assert r.status_code == 200
    o = r.json()
    for campo in (
        "plataformas",
        "contas",
        "equipes",
        "marcas",
        "redes",
        "centros_custo",
        "agentes",
    ):
        assert o[campo] == [], campo
    assert o["usuarios"]
    # O Resumo nasce vazio (sem centro na consulta).
    r = await client.get("/api/pricing/resumo", params={"area": "valuation"})
    assert r.status_code == 200, r.text
    assert r.json() == {"linhas": [], "cortado": False}


@pytest.mark.asyncio
async def test_quem_le_e_quem_leva_403(client: AsyncClient, auth_as, cenario, db: AsyncSession):
    c = cenario
    auth_as(c["admin"])
    valuation = (await client.post("/api/pricing/tarefas", json=_da_area("valuation"))).json()
    compras = (await client.post("/api/pricing/tarefas", json=_da_area("compras"))).json()
    financeiro = _pessoa(
        "financeiro",
        permissions={"financeiro_valuation": TUDO, "valuation": TUDO, "faturas": TUDO},
    )
    comprador = _pessoa("comprador", permissions={"importacao": TUDO})
    nada = _pessoa("nada")
    db.add_all([financeiro, comprador, nada])
    await db.commit()

    def _leituras(area: str) -> tuple[tuple[str, dict], ...]:
        return (
            ("/api/pricing/tarefas", {"area": area}),
            ("/api/pricing/tarefas/opcoes", {"area": area}),
            ("/api/pricing/resumo", {"area": area}),
        )

    # A Valuation: só o administrador.
    for quem in (financeiro, comprador, nada, c["londres"]):
        auth_as(quem)
        for caminho, params in _leituras("valuation"):
            r = await client.get(caminho, params=params)
            assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY), (quem.name, caminho)
    # A Compras: M-823 (Eduardo 12/12/2026), o Gerente é só do administrador. Quem tem o ver de
    # `importacao` (até 12/12 lia) e quem não tem (até 12/12, o 403 com o recurso `importacao`):
    # 403 {"code": "admin_only"}.
    for quem in (comprador, financeiro, nada, c["londres"]):
        auth_as(quem)
        for caminho, params in _leituras("compras"):
            r = await client.get(caminho, params=params)
            assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY), (quem.name, caminho)
    # Incluir, editar e excluir: só o administrador (também para quem tem o ver de `importacao`).
    for quem in (comprador, financeiro):
        auth_as(quem)
        for area, tarefa in (("compras", compras), ("valuation", valuation)):
            r = await client.post("/api/pricing/tarefas", json=_da_area(area))
            assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY)
            r = await client.patch(f"/api/pricing/tarefas/{tarefa['id']}", json={"tarefa": "x"})
            assert r.status_code == 403
            r = await client.delete(f"/api/pricing/tarefas/{tarefa['id']}")
            assert r.status_code == 403
    # O administrador lê as duas.
    auth_as(c["admin"])
    for area in ("valuation", "compras"):
        for caminho, params in _leituras(area):
            assert (await client.get(caminho, params=params)).status_code == 200
    r = await client.get("/api/pricing/tarefas", params={"area": "compras"})
    assert [t["id"] for t in r.json()] == [compras["id"]]
    r = await client.get("/api/pricing/tarefas", params={"area": "valuation"})
    assert [t["id"] for t in r.json()] == [valuation["id"]]


# ------------------------------------------------------------------ o disparo


async def _tarefa_da_area(db: AsyncSession, area: str, **kw: Any) -> PricingTarefa:
    t = PricingTarefa(
        area=area,
        segment_id=None,
        plataformas=[],
        conta_ids=[],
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


def _envios() -> list[tuple[str, str]]:
    return [(d, t) for _, t, ds in _Threema.envios for d in ds]


@pytest.mark.asyncio
async def test_valuation_e_compras_cobram_e_informam_sem_linha_no_resumo(db: AsyncSession, c):
    valuation = await _tarefa_da_area(
        db,
        "valuation",
        cobranca_tipo="usuario",
        cobranca_usuario_id=c["londres"].id,
        informativo_tipo="usuario",
        informativo_usuario_id=c["israel"].id,
    )
    compras = await _tarefa_da_area(
        db,
        "compras",
        texto="Cotar o frete",
        cobranca_tipo="usuario",
        cobranca_usuario_id=c["marrocos"].id,
    )
    nenhuma = await _tarefa_da_area(db, "compras", texto="Ninguém cobra")
    # Uma tarefa da Vendas na mesma passada: as novas não a derrubam nem se misturam.
    await _tarefa(db, c)
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["disparadas"], out["cobradas"], out["informativos"], out["falhas"]) == (4, 3, 1, 0)
    da_area = [(d, t) for d, t in _envios() if "valuation" in t or "Cotar o frete" in t]
    # Só a "Tarefa: …" (sem "Centro de custo" e sem "Agente", que são da Contas).
    assert sorted(da_area) == sorted(
        [
            ("LONDRE01", CORPO_DA_MENSAGEM),
            ("ISRAEL01", f"{INFO}\n{CORPO_DA_MENSAGEM}"),
            ("MARROC01", "Tarefa: Cotar o frete"),
        ]
    )
    assert not [t for _d, t in _envios() if "Ninguém cobra" in t]
    # NADA no Resumo das áreas novas (só a cobrança da Vendas grava), nem sino.
    linhas = await _linhas(db)
    assert {r.area for r in linhas.values()} == {"vendas"}
    assert not {r.tarefa_id for r in linhas.values()} & {valuation.id, compras.id, nenhuma.id}
    assert not [
        a
        for a in await _alertas(db, AlertType.GENERIC)
        if str(valuation.id) in a.dedupe_key or str(compras.id) in a.dedupe_key
    ]


@pytest.mark.asyncio
async def test_a_cobranca_que_nao_chega_vai_ao_sino_com_o_link_da_tela(db: AsyncSession, c):
    valuation = await _tarefa_da_area(
        db, "valuation", cobranca_tipo="usuario", cobranca_usuario_id=c["sem_threema"].id
    )
    compras = await _tarefa_da_area(
        db, "compras", texto="Outra", cobranca_tipo="usuario", cobranca_usuario_id=None
    )
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["cobradas"], out["falhas"]) == (2, 0)
    assert _Threema.envios == []
    sinos = {
        a.payload["tarefa_id"]: a
        for a in await _alertas(db, AlertType.GENERIC)
        if a.dedupe_key.startswith("precos_tarefa_cobranca:")
    }
    assert set(sinos) == {str(valuation.id), str(compras.id)}
    assert sinos[str(valuation.id)].payload["link"] == LINK_VALUATION
    assert sinos[str(compras.id)].payload["link"] == LINK_COMPRAS
    assert "paris sem Threema" in sinos[str(valuation.id)].message
    assert "Agente" not in sinos[str(valuation.id)].message
    assert await _linhas(db) == {}
