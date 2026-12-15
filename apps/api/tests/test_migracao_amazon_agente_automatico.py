"""A 0655 põe no automático os canais da Amazon que já têm o agente (Marco, 15/12/2026).

Roda a migration de verdade no schema de teste, com canais FABRICADOS (nunca a produção). O que
não pode falhar: só o e-mail da Amazon em `humano`, com o agente ligado e com integração, vira
`auto`; o resto (a Amazon em `observar`, a sem agente, a só de e-mail sem integração e as outras
plataformas) fica como está; e o downgrade devolve.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.models import AtendimentoCanal, Base, Integration
from app.security.cipher import encrypt_json

_MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "0655_amazon_agente_automatico.py"
)


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0655", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = Base.metadata.schema
    return mod


async def _rodar(db, mod, passo: str) -> None:
    def _executar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    conn = await db.connection()
    await conn.run_sync(_executar)
    await db.commit()


async def _semear(db, make_user) -> dict[str, AtendimentoCanal]:
    dono = await make_user()

    def _integracao(plataforma: str, nome: str) -> Integration:
        return Integration(
            user_id=dono.id,
            platform=plataforma,
            name=nome,
            credentials=encrypt_json({"access_token": "t", "refresh_token": "r"}),
        )

    integracoes = {
        nome: _integracao(plataforma, nome)
        for nome, plataforma in (
            ("kia", "amazon"),
            ("vr", "amazon"),
            ("sem_agente", "amazon"),
            ("copiloto", "amazon"),
            ("barbosa", "shopee"),
        )
    }
    db.add_all(integracoes.values())
    await db.flush()

    def _canal(nome: str, plataforma: str, canal: str, modo: str, agente: bool) -> AtendimentoCanal:
        return AtendimentoCanal(
            integration_id=integracoes[nome].id,
            plataforma=plataforma,
            canal=canal,
            modo=modo,
            agente=agente,
        )

    canais = {
        "kia": _canal("kia", "amazon", "email", "humano", True),
        "vr": _canal("vr", "amazon", "email", "observar", False),
        "sem_agente": _canal("sem_agente", "amazon", "email", "humano", False),
        "copiloto": _canal("copiloto", "amazon", "email", "copiloto", True),
        "barbosa": _canal("barbosa", "shopee", "chat", "humano", True),
        "so_email": AtendimentoCanal(
            plataforma="amazon",
            canal="email",
            externo_ref="amazon:nova",
            modo="humano",
            agente=True,
        ),
    }
    db.add_all(canais.values())
    await db.commit()
    return canais


async def _modos(db, canais: dict[str, AtendimentoCanal]) -> dict[str, str]:
    saida = {}
    for nome, canal in canais.items():
        await db.refresh(canal)
        saida[nome] = canal.modo
    return saida


async def test_so_a_amazon_com_o_agente_vai_para_o_automatico(db, make_user):
    mod = _carregar()
    canais = await _semear(db, make_user)

    await _rodar(db, mod, "upgrade")

    assert await _modos(db, canais) == {
        "kia": "auto",
        "vr": "observar",
        "sem_agente": "humano",
        "copiloto": "copiloto",
        "barbosa": "humano",
        "so_email": "humano",
    }
    # Rodar de novo não muda nada.
    await _rodar(db, mod, "upgrade")
    assert (await _modos(db, canais))["kia"] == "auto"


async def test_o_downgrade_devolve_a_amazon_para_a_pessoa(db, make_user):
    mod = _carregar()
    canais = await _semear(db, make_user)
    await _rodar(db, mod, "upgrade")

    await _rodar(db, mod, "downgrade")

    modos = await _modos(db, canais)
    assert modos["kia"] == "humano" and modos["barbosa"] == "humano"
    assert modos["vr"] == "observar" and modos["copiloto"] == "copiloto"
