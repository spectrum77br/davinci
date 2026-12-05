# ruff: noqa: S608 — SQL só com nomes fixos deste teste, no schema de teste (conftest)
"""M-498 (05/12/2026): altura, largura, comprimento e peso saem do segmento.

Este é o código, que vai ao ar ANTES da migration 0571: o modelo e os schemas não têm mais os 4
campos. GET /api/segments e /tree deixam de devolvê-los; POST e PATCH que ainda os mandem
respondem sem erro e não gravam nada. Com o banco de HOJE (as 4 colunas ainda lá, com valor), o
que já está gravado não muda.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Segment

MEDIDAS = ("altura", "largura", "comprimento", "peso")
# Mala bordo em 05/12/2026 (altura x largura x comprimento, peso): 23 x 35 x 52, 7 kg.
MALA_BORDO = {"altura": "23", "largura": "35", "comprimento": "52", "peso": "7"}
OUTRAS = {"altura": "1.5", "largura": "2", "comprimento": "3", "peso": "0.25"}


def _perms() -> dict:
    return {"segmentos": {"view": True, "edit": True, "delete": False}}


def _nos(arvore: list[dict]) -> list[dict]:
    out: list[dict] = []
    for n in arvore:
        out.append(n)
        out.extend(_nos(n.get("children") or []))
    return out


async def _semear(db: AsyncSession) -> tuple[Segment, Segment]:
    raiz = Segment(name="Mala", slug=f"mala-{uuid.uuid4().hex[:6]}")
    db.add(raiz)
    await db.flush()
    filho = Segment(name="mala bordo", slug=f"bordo-{uuid.uuid4().hex[:6]}", parent_id=raiz.id)
    db.add(filho)
    await db.commit()
    return raiz, filho


def test_modelo_sem_as_4_colunas():
    assert set(MEDIDAS).isdisjoint(Segment.__table__.c.keys())


async def test_get_e_tree_sem_as_4_medidas(client, db, make_user, auth_as):
    auth_as(await make_user(permissions=_perms()))
    raiz, filho = await _semear(db)

    r = await client.get("/api/segments")
    assert r.status_code == 200, r.text
    linhas = {n["id"]: n for n in r.json()}
    assert {str(raiz.id), str(filho.id)} <= set(linhas)
    for n in linhas.values():
        assert set(MEDIDAS).isdisjoint(n), n

    r = await client.get("/api/segments/tree")
    assert r.status_code == 200, r.text
    nos = _nos(r.json())
    assert {str(raiz.id), str(filho.id)} <= {n["id"] for n in nos}
    for n in nos:
        assert set(MEDIDAS).isdisjoint(n), n


async def test_com_o_banco_de_hoje_post_e_patch_nao_gravam_as_medidas(
    client, db, make_user, auth_as
):
    """As 4 colunas ainda no banco (o código vai ao ar antes da migration): o que está gravado
    não muda, e o corpo com as 4 medidas é aceito sem gravar."""
    auth_as(await make_user(permissions=_perms()))
    for c in MEDIDAS:
        await db.execute(text(f"ALTER TABLE segments ADD COLUMN {c} NUMERIC(10, 3)"))
    await db.commit()
    try:
        raiz, filho = await _semear(db)
        sets = ", ".join(f"{c} = :{c}" for c in MEDIDAS)
        await db.execute(
            text(f"UPDATE segments SET {sets} WHERE id = :id"),
            {"id": filho.id, **{c: Decimal(v) for c, v in MALA_BORDO.items()}},
        )
        await db.commit()

        async def medidas(sid) -> dict[str, Decimal | None]:
            linha = (
                await db.execute(
                    text(f"SELECT {', '.join(MEDIDAS)} FROM segments WHERE id = :id"), {"id": sid}
                )
            ).one()
            return dict(zip(MEDIDAS, linha, strict=True))

        # GET com as colunas no banco: 200 e sem os 4 campos.
        for rota in ("/api/segments", "/api/segments/tree"):
            r = await client.get(rota)
            assert r.status_code == 200, r.text
            assert all(set(MEDIDAS).isdisjoint(n) for n in _nos(r.json()))

        # PATCH só com as medidas: 200, nada muda.
        r = await client.patch(f"/api/segments/{filho.id}", json=OUTRAS)
        assert r.status_code == 200, r.text
        assert set(MEDIDAS).isdisjoint(r.json())
        # PATCH com as medidas e o nome: o nome muda, as medidas não.
        r = await client.patch(
            f"/api/segments/{filho.id}", json={**OUTRAS, "name": "mala bordo nova"}
        )
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "mala bordo nova"
        assert set(MEDIDAS).isdisjoint(r.json())
        assert await medidas(filho.id) == {c: Decimal(v) for c, v in MALA_BORDO.items()}

        # POST com as medidas: 201, sem os campos, e a linha nova fica sem medida.
        r = await client.post(
            "/api/segments", json={"name": f"Nova {uuid.uuid4().hex[:6]}", **OUTRAS}
        )
        assert r.status_code == 201, r.text
        assert set(MEDIDAS).isdisjoint(r.json())
        assert await medidas(uuid.UUID(r.json()["id"])) == dict.fromkeys(MEDIDAS)
        # A raiz (sem medida) continua sem.
        assert await medidas(raiz.id) == dict.fromkeys(MEDIDAS)
    finally:
        await db.rollback()
        for c in MEDIDAS:
            await db.execute(text(f"ALTER TABLE segments DROP COLUMN IF EXISTS {c}"))
        await db.commit()
