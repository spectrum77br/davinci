"""M-777 (11/12/2026) — Financeiro › Valuation › A Receber segue o cadastro de Plataforma.

A ordem das colunas de marketplace do snapshot (`/api/financeiro/valuation/saldo-marketplace`)
é a do cadastro (Cadastros › Contas › Plataforma), no lugar da lista fixa _SALDO_MKT_ORDEM. Chave
fora do cadastro vai para o fim, em A–Z. Só as chaves que vieram no snapshot (nenhuma coluna
vazia). As chaves, os valores e os totais não mudam.
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import date

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, UserRole, UserStatus
from app.models.plataforma import Plataforma
from app.routers.financeiro import _make_valuation_token, _ordem_colunas_marketplace
from app.services import plataformas as svc_plataformas
from app.services.plataformas import RESERVA_PLATAFORMAS
from tests.conftest import TEST_SCHEMA

# A lista fixa de antes (para provar que, com o cadastro de hoje, só muda o que o texto pede).
_ANTIGA = ["ml", "shopee", "amazon", "magalu", "tiktok", "shein", "temu", "aliexpress"]
_RESERVA = [p["codigo"] for p in RESERVA_PLATAFORMAS]


@pytest_asyncio.fixture(autouse=True)
async def _sem_leitura_guardada():
    """O serviço guarda a última leitura do cadastro no processo: cada teste começa e termina sem ela."""
    svc_plataformas._ultima = None
    yield
    svc_plataformas._ultima = None


async def _admin(db: AsyncSession) -> User:
    email = f"m777-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}", email=email,
        role=UserRole.ADMIN, status=UserStatus.ACTIVE,
        permissions={}, sales_teams=None,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


def _headers() -> dict[str, str]:
    token, _ = _make_valuation_token()
    return {"X-Valuation-Token": token}


async def _snapshot(db: AsyncSession, por_loja: list[dict]) -> None:
    await db.execute(text(f"""
        CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".valuation_marketplace_saldo_diario (
            data date PRIMARY KEY,
            total_a_receber numeric(16,2) NOT NULL DEFAULT 0,
            total_disponivel numeric(16,2) NOT NULL DEFAULT 0,
            por_loja jsonb NOT NULL DEFAULT '[]'::jsonb,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
    """))
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".valuation_marketplace_saldo_diario'))
    await db.execute(
        text(f"""
            INSERT INTO "{TEST_SCHEMA}".valuation_marketplace_saldo_diario
                (data, total_a_receber, total_disponivel, por_loja)
            VALUES (:d, 0, 0, CAST(:p AS jsonb))
        """),
        {"d": date(2026, 12, 11), "p": json.dumps(por_loja)},
    )
    await db.commit()


async def _cadastro(db: AsyncSession, pares: list[tuple[str, str]]) -> None:
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".plataformas'))
    for i, (codigo, nome) in enumerate(pares, 1):
        db.add(Plataforma(codigo=codigo, nome=nome, ordem=i))
    await db.commit()


def test_ordem_e_a_do_cadastro_e_fora_vai_para_o_fim_em_a_z() -> None:
    cadastro = [dict(p) for p in RESERVA_PLATAFORMAS]
    presentes = {"shopee", "ml", "zeta", "temu", "tiktok", "alfa", "amazon"}
    # Temu antes de TikTok (ordem do cadastro); 'alfa' e 'zeta' fora do cadastro, no fim, A–Z.
    assert _ordem_colunas_marketplace(presentes, cadastro) == [
        "ml", "shopee", "amazon", "temu", "tiktok", "alfa", "zeta",
    ]
    # Só as que vieram: nenhuma coluna a mais.
    assert _ordem_colunas_marketplace(set(), cadastro) == []
    # 'mercadolivre' é o ML (fica no lugar dele); a chave continua a gravada.
    assert _ordem_colunas_marketplace({"shopee", "mercadolivre"}, cadastro) == ["mercadolivre", "shopee"]


def test_com_o_cadastro_de_hoje_as_colunas_sao_as_mesmas() -> None:
    cadastro = [dict(p) for p in RESERVA_PLATAFORMAS]
    presentes = set(_ANTIGA) | {"carrefour"}
    novo = _ordem_colunas_marketplace(presentes, cadastro)
    assert sorted(novo) == sorted(presentes)
    assert novo == [c for c in _RESERVA if c in presentes]


@pytest.mark.asyncio
async def test_rota_segue_o_cadastro_e_os_valores_nao_mudam(
    db: AsyncSession, client: AsyncClient, auth_as: Callable[[User | None], None],
) -> None:
    admin = await _admin(db)
    await _snapshot(db, [
        {"loja": "Atlas - ml sho", "shopee": {"disponivel": 10, "a_receber": 5},
         "ml": {"disponivel": 1, "a_receber": 2}, "nova": {"disponivel": 7, "a_receber": 3}},
        {"loja": "Barbosa - tt", "tiktok": {"disponivel": 4, "a_receber": 6},
         "temu": {"disponivel": 0, "a_receber": 1}},
    ])
    # O cadastro com outra ordem (Shopee primeiro, Temu antes de TikTok).
    await _cadastro(db, [("shopee", "Shopee"), ("ml", "ML"), ("temu", "Temu"), ("tiktok", "TikTok")])
    auth_as(admin)
    r = await client.get("/api/financeiro/valuation/saldo-marketplace", headers=_headers())
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["marketplaces"] == ["shopee", "ml", "temu", "tiktok", "nova"]
    # As células continuam com a chave gravada e os mesmos números.
    atlas = next(lj for lj in corpo["lojas"] if lj["saldos"].get("ml"))
    assert atlas["saldos"]["ml"]["a_receber"] == 2
    assert atlas["saldos"]["shopee"]["disponivel"] == 10
    assert atlas["saldos"]["nova"]["a_receber"] == 3
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".plataformas'))
    await db.commit()
