"""M-825 (13/12/2026): o Gerente do Jurídico — a área 'juridico' nas tarefas e no Resumo.

Pedido do dono (12/12/2026): a Ouvidoria › Jurídico ganha a aba Gerente (Tarefas | Resumo |
Chamados), só do administrador (M-823: o Gerente inteiro é só do administrador). A área nova
funciona como a Valuation e a Compras (M-801, 0625): sem centro de custo, plataforma e conta, sem
marcas e redes, sem o centro do cadastro e o Agente (só da Contas); a cobrança é Nenhuma ou um
usuário, o Informativo Nenhum ou um usuário, e nada grava no Resumo.

Aqui: a 0632 (uma ponta só; os 3 CHECKs aceitam a área nova; desce e sobe); a regra e o link da
área; o Incluir e o que a área recusa; quem lê e quem leva 403 (quem tem a Denúncia, que abre o
Jurídico, também leva); o disparo (só "Tarefa: …", sem linha no Resumo; a falha vai ao sino com o
link do Gerente do Jurídico).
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

from app.models import AlertType, Base, PricingTarefa, UserRole
from app.models.pricing_tarefa import (
    AREA_JURIDICO,
    AREAS,
    AREAS_COMO_CONTAS,
    AREAS_SEM_CENTRO,
)
from app.services import gerentes
from app.services import precos_tarefas_disparo as disparo
from tests.test_precos_tarefas import _pessoa, cenario  # noqa: F401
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
_MIGRATION = _RAIZ / "alembic" / "versions" / "0632_pricing_tarefas_juridico.py"
REVISAO = "0632_pricing_tarefas_juridico"
# A ponta do main na hora de publicar (a 0632 vai sempre por cima dela: uma ponta só).
DOWN = "0630_anuncios_lixeira"
ADMIN_ONLY = {"code": "admin_only"}
TUDO = {"view": True, "edit": True, "delete": True}
LINK_JURIDICO = "/ouvidoria/juridico?aba=gerente&gerente=resumo"
TEXTO = "Conferir as publicações 1.Diário 2.Jusbrasil"
CORPO_DA_MENSAGEM = "Tarefa: Conferir as publicações\n1. Diário\n2. Jusbrasil"
INFO = "Informativo, sem cobrança"
ANTES = (
    "vendas",
    "estoque",
    "marketing",
    "conciliacao",
    "pedidos",
    "contas",
    "atendimento",
    "valuation",
    "compras",
)


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0632", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ a migration 0632


def test_0632_uma_ponta_so_com_as_listas_do_model():
    mod = _carregar()
    assert mod.revision == REVISAO
    assert mod.down_revision == DOWN
    assert mod.AREAS_ANTES == ANTES
    # M-830 (0638): a Chamados vem depois; a 0632 tem a lista dela (fixa).
    assert mod.AREAS == AREAS[:10] == (*ANTES, "juridico")
    assert AREAS[10:] == ("chamados",)
    assert (
        mod.SEM_CENTRO
        == AREAS_SEM_CENTRO
        == (
            "marketing",
            "contas",
            "valuation",
            "compras",
            "juridico",
        )
    )
    assert mod.SEM_CENTRO_ANTES == AREAS_SEM_CENTRO[:4]
    # O centro do cadastro e o Agente seguem só da Contas; a área nova é "como a Contas".
    assert AREAS_COMO_CONTAS == ("contas", "valuation", "compras", "juridico")
    # O texto dos CHECKs é o do model (o que o SQLAlchemy grava no banco de teste).
    tabela = PricingTarefa.__table__
    no_model = {
        ck.name: str(ck.sqltext)
        for ck in tabela.constraints
        if getattr(ck, "name", None) in ("ck_pricing_tarefas_area", "ck_pricing_tarefas_centro")
    }
    checks = {nome: expr for _t, nome, expr in mod.CHECKS}
    # M-830 (0638): a área ganhou a Chamados depois; o CHECK de área da 0632 é o "antes" da 0638 (o
    # model, que hoje é o da 0638, é conferido em test_gerentes_m828). O do centro a 0638 não muda.
    spec = importlib.util.spec_from_file_location(
        "migration_0638",
        _RAIZ / "alembic" / "versions" / "0638_pricing_resumo_melhoria_equipe.py",
    )
    m0638 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m0638)
    antes_da_0638 = {n: e for _t, n, e in m0638.CHECKS_ANTES}
    assert checks["ck_pricing_tarefas_area"] == antes_da_0638["ck_pricing_tarefas_area"]
    assert (
        checks["ck_pricing_tarefas_resumo_area"] == antes_da_0638["ck_pricing_tarefas_resumo_area"]
    )
    assert checks["ck_pricing_tarefas_centro"] == no_model["ck_pricing_tarefas_centro"]
    assert checks["ck_pricing_tarefas_resumo_area"] == checks["ck_pricing_tarefas_area"]
    # Os de antes são os da 0625 (a última que mexeu neles).
    spec = importlib.util.spec_from_file_location(
        "migration_0625",
        _RAIZ / "alembic" / "versions" / "0625_pricing_tarefas_valuation_compras.py",
    )
    m0625 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m0625)
    assert {n: e for _t, n, e in mod.CHECKS_ANTES} == {n: e for _t, n, e in m0625.CHECKS}
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    pontas = roteiro.get_heads()
    assert len(pontas) == 1, pontas
    corrente = {r.revision for r in roteiro.walk_revisions("base", pontas[0])}
    assert {REVISAO, DOWN, "0625_pricing_tarefas_valuation_compras"} <= corrente


@pytest.mark.asyncio
async def test_0632_aceita_o_juridico_sem_centro_desce_e_sobe(db: AsyncSession, capsys):
    mod = _carregar()
    rascunho = f"{Base.metadata.schema}_m0632"
    tarefas = f'"{rascunho}".pricing_tarefas'
    resumo = f'"{rascunho}".pricing_tarefas_resumo'
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # Só o que a 0632 toca, com os CHECKs de antes (os da 0625).
    antes = "(" + ", ".join(f"'{a}'" for a in ANTES) + ")"
    await db.execute(
        text(
            f"CREATE TABLE {tarefas} (id uuid PRIMARY KEY, segment_id uuid, "
            "area text NOT NULL DEFAULT 'vendas', "
            f"CONSTRAINT ck_pricing_tarefas_area CHECK (area IN {antes}), "
            "CONSTRAINT ck_pricing_tarefas_centro CHECK "
            "(segment_id IS NOT NULL OR area IN ('marketing', 'contas', 'valuation', 'compras')))"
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
        text(f"INSERT INTO {tarefas} (id, area) VALUES (:i, 'compras')"), {"i": uuid.uuid4()}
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

    # Antes: a área nova é recusada.
    await _recusa(tarefas, area="juridico")
    await _recusa(resumo, area="juridico")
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
        # A área nova, sem centro; as de antes, como antes.
        await _gravar(tarefas, area="juridico")
        await _gravar(tarefas, area="juridico", segment_id=None)
        await _gravar(resumo, area="juridico")
        await _gravar(tarefas, area="compras")
        await _gravar(tarefas, area="valuation")
        await _recusa(tarefas, area="vendas")
        await _recusa(tarefas, area="estoque")
        await _recusa(tarefas, area="xyz", segment_id=centro)
        await _recusa(resumo, area="xyz")

        await _passo("downgrade")
        assert (
            "[0632] saíram 2 tarefa(s) e 1 linha(s) do Resumo do Jurídico"
            in capsys.readouterr().out
        )
        # As de antes ficam (2 do começo + compras + valuation); o Resumo volta a 1.
        assert (await _total(tarefas), await _total(resumo)) == (4, 1)
        await _recusa(tarefas, area="juridico")
        await _recusa(resumo, area="juridico")
        await _gravar(tarefas, area="compras")

        await _passo("upgrade")
        await _gravar(tarefas, area="juridico")
        await _recusa(tarefas, area="vendas")
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


@pytest.mark.asyncio
async def test_o_banco_aceita_o_juridico_sem_centro(db: AsyncSession, cenario):
    def _t(**kw: Any) -> PricingTarefa:
        return PricingTarefa(
            area="juridico", tarefa="x", vezes_por_dia=1, cobranca_tipo="nenhuma", **kw
        )

    db.add(_t())
    await db.commit()
    # O centro do cadastro e o Agente seguem só da Contas (o CHECK `so_na_contas`).
    t = _t()
    t.agente_tipo = "cliente"
    db.add(t)
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
    t = _t()
    t.centro_custo_ids = [uuid.uuid4()]
    db.add(t)
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()


# ------------------------------------------------------------------ a regra da área


def test_a_regra_e_o_link_do_juridico():
    assert AREA_JURIDICO == "juridico"
    assert "juridico" in gerentes.AREAS_COM_TELA
    assert gerentes.validar_area("juridico") == "juridico"
    regra = gerentes.REGRAS["juridico"]
    assert (regra.nome, regra.so_administrador, regra.aviso_so_quem_ve) == (
        "Jurídico",
        True,
        False,
    )
    assert gerentes.link_do_resumo("juridico") == LINK_JURIDICO
    assert disparo.link_do_resumo(None, "juridico") == LINK_JURIDICO
    assert gerentes.no_aviso("juridico") == "Jurídico › Gerente · "

    admin = _pessoa("admin", role=UserRole.ADMIN)
    advogado = _pessoa("advogado", permissions={"denuncia": TUDO, "tabela_precos": TUDO})
    nada = _pessoa("nada")
    for quem in (advogado, nada):
        for oque in ("tarefas", "resumo"):
            assert not gerentes.pode_ver(quem, "juridico", oque)
            with pytest.raises(HTTPException) as e:
                gerentes.exigir(quem, "juridico", oque)
            assert (e.value.status_code, e.value.detail) == (403, ADMIN_ONLY)
        assert "juridico" not in gerentes.areas_do_resumo(quem)
    for oque in ("tarefas", "resumo"):
        assert gerentes.pode_ver(admin, "juridico", oque)
    assert "juridico" in gerentes.areas_do_resumo(admin)


# ------------------------------------------------------------------ as rotas


def _do_juridico(**kw: Any) -> dict[str, Any]:
    """O corpo do Incluir do Jurídico (o da tela: sem centro, plataforma e conta)."""
    corpo: dict[str, Any] = {
        "area": "juridico",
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
async def test_incluir_e_editar_no_juridico(client: AsyncClient, auth_as, cenario):
    c = cenario
    auth_as(c["admin"])
    # O padrão: sem centro, Nenhuma e Nenhum.
    r = await client.post("/api/pricing/tarefas", json=_do_juridico())
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["area"] == "juridico"
    assert (t["segment_id"], t["segment_ids"], t["plataformas"], t["contas"]) == (None, [], [], [])
    assert (t["cobranca_tipo"], t["informativo_tipo"]) == ("nenhuma", "nenhum")
    # Cobrança e Informativo por usuário.
    r = await client.post(
        "/api/pricing/tarefas",
        json=_do_juridico(
            cobranca_tipo="usuario",
            cobranca_usuario_id=str(c["londres"].id),
            informativo_tipo="usuario",
            informativo_usuario_id=str(c["israel"].id),
        ),
    )
    assert r.status_code == 201, r.text
    # O que a área não tem: 422 com a frase curta.
    recusas = (
        ({"segment_id": str(c["celular"].id)}, "Esta área não tem centro de custo"),
        ({"plataformas": ["amazon"]}, "Esta área não tem centro de custo"),
        ({"cobranca_tipo": "equipe"}, "Nesta área, a cobrança é Nenhuma ou um usuário."),
        ({"cobranca_tipo": "plataforma"}, "Nesta área, a cobrança é Nenhuma ou um usuário."),
        ({"informativo_tipo": "equipe"}, "Informativo: Nenhum ou um usuário."),
        ({"redes": ["instagram"]}, None),
        ({"agente_tipo": "cliente"}, "Centro de custo e Agente: só na Contas."),
    )
    for extra, frase in recusas:
        r = await client.post("/api/pricing/tarefas", json=_do_juridico(**extra))
        assert r.status_code == 422, (extra, r.text)
        if frase:
            assert r.json()["detail"].startswith(frase), (extra, r.json())
    # A edição: a equipe é recusada; a área não muda.
    r = await client.patch(f"/api/pricing/tarefas/{t['id']}", json={"cobranca_tipo": "equipe"})
    assert r.status_code == 422
    r = await client.patch(
        f"/api/pricing/tarefas/{t['id']}", json={"cobranca_tipo": "nenhuma", "area": "vendas"}
    )
    assert r.status_code == 200
    assert (r.json()["cobranca_tipo"], r.json()["area"]) == ("nenhuma", "juridico")
    # A lista é própria (e a da Vendas não a mostra).
    r = await client.get("/api/pricing/tarefas", params={"area": "juridico"})
    assert r.status_code == 200
    assert {x["area"] for x in r.json()} == {"juridico"} and len(r.json()) == 2
    r = await client.get("/api/pricing/tarefas")
    assert not [x for x in r.json() if x["area"] == "juridico"]
    # As opções: sem centros, plataformas, contas, marcas, redes e agentes; os usuários do menu.
    r = await client.get("/api/pricing/tarefas/opcoes", params={"area": "juridico"})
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
    # O Resumo nasce vazio.
    r = await client.get("/api/pricing/resumo", params={"area": "juridico"})
    assert r.status_code == 200, r.text
    assert r.json() == {"linhas": [], "cortado": False}


@pytest.mark.asyncio
async def test_so_o_administrador_le_e_grava_o_gerente_do_juridico(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    c = cenario
    auth_as(c["admin"])
    tarefa = (await client.post("/api/pricing/tarefas", json=_do_juridico())).json()
    # Quem abre o Jurídico (a Denúncia) e quem tem tudo da Vendas: 403 admin_only.
    advogado = _pessoa("advogado", permissions={"denuncia": TUDO})
    vendas = _pessoa("vendas", permissions={"tabela_precos": TUDO, "tabela_precos_tarefas": TUDO})
    nada = _pessoa("nada")
    db.add_all([advogado, vendas, nada])
    await db.commit()
    leituras = (
        ("/api/pricing/tarefas", {"area": "juridico"}),
        ("/api/pricing/tarefas/opcoes", {"area": "juridico"}),
        ("/api/pricing/resumo", {"area": "juridico"}),
    )
    for quem in (advogado, vendas, nada, c["londres"]):
        auth_as(quem)
        for caminho, params in leituras:
            r = await client.get(caminho, params=params)
            assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY), (quem.name, caminho)
        r = await client.post("/api/pricing/tarefas", json=_do_juridico())
        assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY)
        r = await client.patch(f"/api/pricing/tarefas/{tarefa['id']}", json={"tarefa": "x"})
        assert r.status_code == 403
        r = await client.delete(f"/api/pricing/tarefas/{tarefa['id']}")
        assert r.status_code == 403
    # O administrador lê.
    auth_as(c["admin"])
    for caminho, params in leituras:
        assert (await client.get(caminho, params=params)).status_code == 200
    r = await client.get("/api/pricing/tarefas", params={"area": "juridico"})
    assert [t["id"] for t in r.json()] == [tarefa["id"]]


# ------------------------------------------------------------------ o disparo


async def _tarefa_do_juridico(db: AsyncSession, **kw: Any) -> PricingTarefa:
    t = PricingTarefa(
        area="juridico",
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
async def test_o_juridico_cobra_e_informa_sem_linha_no_resumo(db: AsyncSession, c):
    juridico = await _tarefa_do_juridico(
        db,
        cobranca_tipo="usuario",
        cobranca_usuario_id=c["londres"].id,
        informativo_tipo="usuario",
        informativo_usuario_id=c["israel"].id,
    )
    nenhuma = await _tarefa_do_juridico(db, texto="Ninguém cobra")
    # Uma tarefa da Vendas na mesma passada: a nova não a derruba nem se mistura.
    await _tarefa(db, c)
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["disparadas"], out["cobradas"], out["informativos"], out["falhas"]) == (3, 2, 1, 0)
    da_area = [(d, t) for d, t in _envios() if "publicações" in t]
    assert sorted(da_area) == sorted(
        [("LONDRE01", CORPO_DA_MENSAGEM), ("ISRAEL01", f"{INFO}\n{CORPO_DA_MENSAGEM}")]
    )
    assert not [t for _d, t in _envios() if "Ninguém cobra" in t]
    # NADA no Resumo do Jurídico (só a cobrança da Vendas grava), nem sino.
    linhas = await _linhas(db)
    assert {r.area for r in linhas.values()} == {"vendas"}
    assert not {r.tarefa_id for r in linhas.values()} & {juridico.id, nenhuma.id}
    assert not [
        a for a in await _alertas(db, AlertType.GENERIC) if str(juridico.id) in a.dedupe_key
    ]


@pytest.mark.asyncio
async def test_a_cobranca_do_juridico_que_nao_chega_vai_ao_sino_com_o_link_da_tela(
    db: AsyncSession, c
):
    juridico = await _tarefa_do_juridico(
        db, cobranca_tipo="usuario", cobranca_usuario_id=c["sem_threema"].id
    )
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["cobradas"], out["falhas"]) == (1, 0)
    assert _Threema.envios == []
    sinos = [
        a
        for a in await _alertas(db, AlertType.GENERIC)
        if a.dedupe_key.startswith("precos_tarefa_cobranca:")
    ]
    assert [a.payload["tarefa_id"] for a in sinos] == [str(juridico.id)]
    assert sinos[0].payload["link"] == LINK_JURIDICO
    assert "paris sem Threema" in sinos[0].message
    assert await _linhas(db) == {}
