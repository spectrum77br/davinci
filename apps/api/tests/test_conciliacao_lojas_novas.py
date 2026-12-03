"""As contas novas entram na Conciliação (03/12/2026).

O Eduardo: "na conciliação está faltando lojas/contas mercado livre". A 0408 ligou as contas
ML/Shopee/TikTok ativas em 15/10 e a conectada depois nunca entrava (atlas, fiore, Poofy no ML).
Agora `conciliacao_jobs.ligar_lojas_novas` liga antes de cada leva de rodadas, e a 0553 liga as
de hoje no deploy — com a regra de nome da 0408 (o sufixo " (plataforma)" quando o nome existe
em outra plataforma ou já é uma conta), início 24/10/2026, sem a arquivada, sem voltar a
desligada, sem Amazon/Temu e sem ligar de novo a conta reconectada (mesmo nome e plataforma).
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select

from app.models import Base, ConciliacaoLoja, Integration
from app.models.enums import IntegrationPlatform as P
from app.security.cipher import encrypt_json
from app.services import conciliacao_jobs

_MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "0553_conciliacao_lojas_novas.py"
)
INICIO = date(2026, 10, 24)


async def _integracao(db, dono, plataforma, nome, *, arquivada=False, status="active", dia=1):
    integ = Integration(
        user_id=dono.id,
        platform=plataforma,
        name=nome,
        status=status,
        credentials=encrypt_json({"access_token": "tok"}),
        archived_at=datetime(2026, 11, 9, tzinfo=UTC) if arquivada else None,
        created_at=datetime(2026, 11, dia, 12, tzinfo=UTC),
    )
    db.add(integ)
    await db.flush()
    return integ


async def _cenario(db, make_user) -> dict[str, Any]:
    """As contas de produção que importam para a regra (nomes reais, dados de teste)."""
    dono = await make_user()
    i: dict[str, Any] = {}
    # Já ligadas (como em produção): "atlas (shopee)" e a "lucas mei" do ML, que está arquivada
    # e continua ligada.
    i["atlas_shopee"] = await _integracao(db, dono, P.SHOPEE, "Atlas")
    i["lucas_ml"] = await _integracao(db, dono, P.ML, " lucas mei", arquivada=True)
    db.add_all(
        [
            ConciliacaoLoja(
                integration_id=i["atlas_shopee"].id,
                platform=P.SHOPEE,
                conta="atlas (shopee)",
                inicio=INICIO,
            ),
            ConciliacaoLoja(
                integration_id=i["lucas_ml"].id, platform=P.ML, conta="lucas mei", inicio=INICIO
            ),
        ]
    )
    # As que faltam.
    i["atlas_ml"] = await _integracao(db, dono, P.ML, "atlas")
    i["fiore_ml"] = await _integracao(db, dono, P.ML, "fiore")
    i["fiore_shopee"] = await _integracao(db, dono, P.SHOPEE, "Fiore")
    i["luno"] = await _integracao(db, dono, P.SHOPEE, "Luno")
    i["lucas_shopee"] = await _integracao(db, dono, P.SHOPEE, "Lucas MEI")
    i["vr_shopee"] = await _integracao(db, dono, P.SHOPEE, "VR")
    i["vr_tiktok"] = await _integracao(db, dono, P.TIKTOK, "VR")
    # As que não entram.
    i["arquivada"] = await _integracao(db, dono, P.ML, "Vr", arquivada=True)
    i["parada"] = await _integracao(db, dono, P.ML, "parada", status="error")
    i["amazon"] = await _integracao(db, dono, P.AMAZON, "kfa")
    i["temu"] = await _integracao(db, dono, P.TEMU, "Barbosa")
    i["desligada"] = await _integracao(db, dono, P.ML, "desligada")
    # A "lucas mei" do ML reconectada numa integração nova: já está (pela arquivada) — ligar de
    # novo contaria tudo duas vezes.
    i["lucas_ml_nova"] = await _integracao(db, dono, P.ML, "Lucas Mei")
    # A "kia (ml)" cuja integração foi renomeada à mão: a "Kia" nova do ML é ela reconectada.
    i["kia_ml"] = await _integracao(db, dono, P.ML, "Kia Antiga")
    db.add(
        ConciliacaoLoja(
            integration_id=i["kia_ml"].id, platform=P.ML, conta="kia (ml)", inicio=INICIO
        )
    )
    i["kia_ml_nova"] = await _integracao(db, dono, P.ML, "Kia")
    # Nome que quebraria a URL/o Excel, e "Todas" (a opção "Todas as lojas" da tela).
    i["barra"] = await _integracao(db, dono, P.SHOPEE, 'Loja A/B "Pro"')
    i["todas"] = await _integracao(db, dono, P.TIKTOK, "Todas")
    db.add(
        ConciliacaoLoja(
            integration_id=i["desligada"].id,
            platform=P.ML,
            conta="desligada",
            ativa=False,
            inicio=INICIO,
        )
    )
    # Mesmo nome na mesma plataforma: só a mais antiga (a conta é a chave da tela).
    i["dupla2"] = await _integracao(db, dono, P.SHOPEE, "dupla", dia=20)
    i["dupla1"] = await _integracao(db, dono, P.SHOPEE, "Dupla", dia=10)
    await db.commit()
    # Só os ids: `_lojas` expira a sessão e o atributo expirado não carrega fora do await.
    return {k: v.id for k, v in i.items()}


ESPERADAS = {
    ("atlas (ml)", "ml"),
    # fiore existe no ML e na Shopee (nenhuma ligada ainda): as duas ganham o sufixo
    ("fiore (ml)", "ml"),
    ("Fiore (shopee)", "shopee"),
    ("Luno", "shopee"),
    ("Lucas MEI (shopee)", "shopee"),
    ("VR (shopee)", "shopee"),
    ("VR (tiktok)", "tiktok"),
    ("Dupla", "shopee"),
    ("Loja A-B -Pro-", "shopee"),
    ("Todas (tiktok)", "tiktok"),
}


async def _lojas(db) -> dict[str, ConciliacaoLoja]:
    db.expire_all()
    return {lj.conta: lj for lj in (await db.execute(select(ConciliacaoLoja))).scalars()}


def _confere(lojas: dict[str, ConciliacaoLoja], i: dict[str, Any]) -> None:
    for conta, _plat in ESPERADAS:
        loja = lojas[conta]
        assert loja.ativa is True
        assert loja.inicio == INICIO
        assert loja.modo_extrato == "api"
    assert lojas["atlas (ml)"].integration_id == i["atlas_ml"]
    assert lojas["Dupla"].integration_id == i["dupla1"]
    ligadas = {lj.integration_id for lj in lojas.values()}
    for chave in (
        "arquivada",
        "parada",
        "amazon",
        "temu",
        "dupla2",
        "lucas_ml_nova",
        "kia_ml_nova",
    ):
        assert i[chave] not in ligadas, chave
    # A desligada não volta e não ganha outra linha.
    assert lojas["desligada"].ativa is False
    assert sum(1 for lj in lojas.values() if lj.integration_id == i["desligada"]) == 1
    # As de antes não mudam.
    assert lojas["atlas (shopee)"].integration_id == i["atlas_shopee"]
    assert lojas["lucas mei"].integration_id == i["lucas_ml"]
    assert lojas["kia (ml)"].integration_id == i["kia_ml"]


async def test_ligar_lojas_novas_com_a_regra_da_0408(db, make_user):
    i = await _cenario(db, make_user)
    novas = await conciliacao_jobs.ligar_lojas_novas(db)
    await db.commit()
    assert {(n["conta"], n["plataforma"]) for n in novas} == ESPERADAS
    _confere(await _lojas(db), i)
    # Idempotente: a segunda vez não liga nada.
    assert await conciliacao_jobs.ligar_lojas_novas(db) == []


class _Fila:
    def __init__(self) -> None:
        self.jobs: list[tuple[Any, ...]] = []

    async def enqueue_job(self, nome: str, *args: Any, **kw: Any) -> object:
        self.jobs.append((nome, *args))
        return object()


async def test_as_rodadas_ligam_a_conta_nova_antes(db, make_user):
    i = await _cenario(db, make_user)
    fila = _Fila()
    plano = await conciliacao_jobs.enfileirar_rodadas(
        fila, fatura=True, extrato=False, recalculo=True, tag="t", so_plataformas=("ml",)
    )
    contas = {p["conta"] for p in plano}
    assert {"atlas (ml)", "fiore (ml)", "lucas mei"} <= contas
    assert "desligada" not in contas
    assert {str(i["atlas_ml"]), str(i["fiore_ml"])} <= {j[1] for j in fila.jobs}
    _confere(await _lojas(db), i)


async def test_se_ligar_falhar_as_rodadas_das_outras_seguem(db, make_user, monkeypatch):
    i = await _cenario(db, make_user)

    async def _quebra(_session: Any) -> list[dict[str, str]]:
        raise RuntimeError("falhou")

    monkeypatch.setattr(conciliacao_jobs, "ligar_lojas_novas", _quebra)
    plano = await conciliacao_jobs.enfileirar_rodadas(
        _Fila(), fatura=True, extrato=False, recalculo=True, tag="t", so_plataformas=("ml",)
    )
    assert {p["conta"] for p in plano} == {"lucas mei", "kia (ml)"}
    assert i["atlas_ml"] not in {lj.integration_id for lj in (await _lojas(db)).values()}


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0553", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def test_0553_liga_as_contas_de_hoje(db, make_user):
    mod = _carregar()
    assert mod.revision == "0553_conciliacao_lojas_novas"
    assert mod.down_revision == "0552_segments_obedece_margem_minima"
    i = await _cenario(db, make_user)

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    mod.SCHEMA = Base.metadata.schema
    conn = await db.connection()
    await conn.run_sync(_rodar, "upgrade")
    await db.commit()
    lojas = await _lojas(db)
    assert {(c, getattr(lj.platform, "value", lj.platform)) for c, lj in lojas.items()} >= ESPERADAS
    _confere(lojas, i)
    # De novo (a rodada da manhã depois do deploy): nada muda.
    assert await conciliacao_jobs.ligar_lojas_novas(db) == []
    # O downgrade não apaga nada.
    await conn.run_sync(_rodar, "downgrade")
    await db.commit()
    assert set(await _lojas(db)) == set(lojas)
