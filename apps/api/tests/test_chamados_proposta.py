"""O que o Gerente de Chamados responderia (Marco, 14/12/2026).

Enquanto a IA de Chamado responde, o gerente novo lê os mesmos casos e grava no DaVinci o que
responderia. A proposta não é mensagem nem análise, não muda o chamado, vale para o cérebro
desligado, e quem a lê é só o administrador (a lista Casos do Gerente da Chamados)."""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text

from app.models import Base, Chamado, ChamadoCerebro, ChamadoMensagem, ChamadoProposta, UserRole

pytestmark = pytest.mark.asyncio

_LEGADO = "tok-nf-legado"  # noqa: S105
_GERENTE = "cerebro_gerente_teste"  # noqa: S105
_H = {"X-Agent-Token": _GERENTE}


@pytest.fixture
async def cenario(client, make_user, auth_as, db, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "nf_agent_token", _LEGADO)
    db.add(
        ChamadoCerebro(
            nome="Gerente de Chamados",
            token_hash=hashlib.sha256(_GERENTE.encode()).hexdigest(),
            ligada=False,
        )
    )
    await db.commit()
    r = await client.post(
        "/api/chamados/agent/registrar",
        headers={"X-Agent-Token": _LEGADO},
        json={
            "pedido_bling": "303842",
            "origem": "devolucao",
            "conta": "atv",
            "chamado": "T-1",
            "mensagem": "Pedimos a compensação.",
            "status_envio": "enviada",
        },
    )
    assert r.status_code == 200, r.text
    return {"cid": r.json()["chamado_id"]}


async def test_gerente_desligado_grava_a_proposta_e_nada_mais_muda(client, db, cenario):
    antes = (await db.execute(select(func.count()).select_from(ChamadoMensagem))).scalar_one()
    ch = (await db.execute(select(Chamado))).scalar_one()
    mexido = ch.updated_at
    r = await client.post(
        "/api/chamados/agent/proposta",
        headers=_H,
        json={
            "pedido_bling": "303842",
            "ficha": "pare",
            "trava": "aprovação interna parada",
            "faria": "Em 15/12 só olhar Finanças e o tíquete, sem falar com ninguém.",
            "texto": "Precisamos de um dado: o ID do ajuste.",
            "proxima_olhada": "2026-12-15",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["chamado_id"] == cenario["cid"]
    p = (await db.execute(select(ChamadoProposta))).scalar_one()
    assert (p.ficha, p.cerebro_nome) == ("PARE", "Gerente de Chamados")
    assert str(p.proxima_olhada) == "2026-12-15"

    # a segunda troca a primeira (uma por chamado)
    r = await client.post(
        "/api/chamados/agent/proposta",
        headers=_H,
        json={"chamado_id": cenario["cid"], "ficha": "ESPERE", "faria": "Esperar até 22/12."},
    )
    assert r.status_code == 200, r.text
    db.expire_all()
    p = (await db.execute(select(ChamadoProposta))).scalar_one()
    assert (p.ficha, p.faria, p.texto) == ("ESPERE", "Esperar até 22/12.", None)

    # não virou mensagem nem mexeu no chamado
    depois = (await db.execute(select(func.count()).select_from(ChamadoMensagem))).scalar_one()
    assert depois == antes
    ch = (await db.execute(select(Chamado))).scalar_one()
    assert ch.updated_at == mexido and ch.resolvido is False


async def test_proposta_recusa_o_que_nao_vale(client, cenario):
    url = "/api/chamados/agent/proposta"
    corpo = {"pedido_bling": "303842", "faria": "Esperar."}
    assert (await client.post(url, headers={"X-Agent-Token": "x"}, json=corpo)).status_code == 401
    # o token antigo (sem cadastro) não propõe
    legado = await client.post(url, headers={"X-Agent-Token": _LEGADO}, json=corpo)
    assert legado.status_code == 403, legado.text
    assert (await client.post(url, headers=_H, json={"faria": "Esperar."})).status_code == 422
    talvez = await client.post(url, headers=_H, json={**corpo, "ficha": "TALVEZ"})
    assert talvez.status_code == 422
    sumiu = await client.post(url, headers=_H, json={"pedido_bling": "000", "faria": "Esperar."})
    assert sumiu.status_code == 404


async def test_lista_casos_so_do_administrador(client, make_user, auth_as, db, cenario):
    r = await client.post(
        "/api/chamados/agent/proposta",
        headers=_H,
        json={"pedido_bling": "303842", "ficha": "MUDE", "faria": "Pedir o ID do ajuste."},
    )
    assert r.status_code == 200, r.text
    auth_as(await make_user(permissions={"chamados": {"view": True, "edit": True}}))
    assert (await client.get("/api/chamados/ia/propostas")).status_code == 403
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.get("/api/chamados/ia/propostas")
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["abertos"], d["sem_proposta"]) == (1, 0)
    (linha,) = d["propostas"]
    assert (linha["pedido_bling"], linha["ficha"], linha["gerente"]) == (
        "303842",
        "MUDE",
        "Gerente de Chamados",
    )
    # encerrado sai da lista de abertos e volta com abertos=false
    ch = (await db.execute(select(Chamado))).scalar_one()
    ch.resolvido = True
    await db.commit()
    assert (await client.get("/api/chamados/ia/propostas")).json()["propostas"] == []
    todos = (await client.get("/api/chamados/ia/propostas?abertos=false")).json()
    assert len(todos["propostas"]) == 1


# ================================================================ a migration 0651


async def _desenho(db, schema: str) -> tuple[list[tuple], list[tuple]]:
    """Colunas e chaves da `chamado_propostas` num schema (as chaves sem o nome do schema)."""
    colunas = await db.execute(
        text(
            "SELECT column_name, data_type, is_nullable, column_default"
            " FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name = 'chamado_propostas' ORDER BY column_name"
        ),
        {"s": schema},
    )
    chaves = await db.execute(
        text(
            "SELECT c.conname, c.contype::text, c.confdeltype::text,"
            " replace(pg_get_constraintdef(c.oid), :q, '')"
            " FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid"
            " JOIN pg_namespace n ON n.oid = t.relnamespace"
            " WHERE n.nspname = :s AND t.relname = 'chamado_propostas'"
            # o PG 18 lista também os NOT NULL como restrição
            " AND c.contype IN ('p', 'u', 'f') ORDER BY c.conname"
        ),
        {"s": schema, "q": f"{schema}."},
    )
    return [tuple(x) for x in colunas.all()], [tuple(x) for x in chaves.all()]


async def test_migration_0651_igual_ao_modelo_e_desce(db):
    spec = importlib.util.spec_from_file_location(
        "migration_0651",
        Path(__file__).resolve().parents[1] / "alembic/versions/0651_chamado_propostas.py",
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0651_chamado_propostas"
    assert mod.down_revision == "0650_devolucao_pedido_financeiro"
    modelo = Base.metadata.schema
    r = f"{modelo}_m0651"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(text(f'CREATE TABLE "{r}".chamados (id uuid PRIMARY KEY)'))
    await db.execute(text(f'CREATE TABLE "{r}".chamados_cerebros (id uuid PRIMARY KEY)'))
    await db.commit()
    mod.SCHEMA = r

    async def _rodar(funcao):
        conn = await db.connection()

        def _na_conexao(c):
            with Operations.context(MigrationContext.configure(c)):
                funcao()

        await conn.run_sync(_na_conexao)
        await db.commit()

    try:
        await _rodar(mod.upgrade)
        colunas, chaves = await _desenho(db, r)
        assert len(colunas) == 15 and len(chaves) == 4
        assert (colunas, chaves) == await _desenho(db, modelo)
        # some com o chamado; o cérebro apagado só solta a proposta
        ch, ce = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
        # `r` é o schema de rascunho deste teste (nome fixo): nada de fora entra no SQL.
        for sql in (
            f"INSERT INTO \"{r}\".chamados VALUES ('{ch}')",  # noqa: S608
            f"INSERT INTO \"{r}\".chamados_cerebros VALUES ('{ce}')",  # noqa: S608
            f'INSERT INTO "{r}".chamado_propostas (id, chamado_id, cerebro_id, faria)'  # noqa: S608
            f" VALUES ('{ce}', '{ch}', '{ce}', 'Esperar.')",
            f'DELETE FROM "{r}".chamados_cerebros',  # noqa: S608
        ):
            await db.execute(text(sql))
        solta = await db.execute(text(f'SELECT cerebro_id FROM "{r}".chamado_propostas'))  # noqa: S608
        assert solta.scalar_one() is None
        await db.execute(text(f'DELETE FROM "{r}".chamados'))  # noqa: S608
        sobrou = await db.execute(text(f'SELECT count(*) FROM "{r}".chamado_propostas'))  # noqa: S608
        assert sobrou.scalar_one() == 0
        await db.commit()
        await _rodar(mod.downgrade)
        assert await _desenho(db, r) == ([], [])
    finally:
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
