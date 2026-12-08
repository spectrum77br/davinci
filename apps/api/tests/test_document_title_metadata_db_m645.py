"""M-645: a cópia do worker usa a regra real dos cadastros, em transação somente leitura."""

import pytest
from sqlalchemy import text

from app.erp_local.product_title_metadata import read_metadata
from tests.test_estoque_movimentacao import cena as cena
from tests.test_estoque_movimentacao import variantes as variantes


@pytest.mark.asyncio
async def test_worker_copy_reads_tags_colors_conditions_and_fails_if_center_cannot_be_read(
    db, cena, variantes, monkeypatch
):
    # Fixtures de cadastro sintético já usadas na Movimentação; nenhuma API/ERP real.
    await db.rollback()
    await db.execute(text("SET TRANSACTION READ ONLY"))
    try:
        rows = await read_metadata(db, ["a001.ci", "a001.pi", "z2825", "novo.sem.cadastro"])
        assert rows["a001.ci"] == rows["a001.pi"]
        assert rows["a001.ci"]["cor"] == "Preto"
        assert rows["z2825"]["modelo"] == "A17"
        assert rows["z2825"]["condicoes"] == ["Salvado"]
        assert rows["novo.sem.cadastro"] == {
            "cor": None,
            "modelo": None,
            "condicoes": [],
            "china": None,
            "centro": None,
        }
        assert (await db.execute(text("SHOW transaction_read_only"))).scalar_one() == "on"

        from app.services import importacao_estoque

        async def failed(*_args, **_kwargs):
            raise RuntimeError("centro indisponível")

        monkeypatch.setattr(importacao_estoque, "centros_de_custo", failed)
        # A lista pode degradar para a regra sem Centro. Documento do cliente nunca pode.
        with pytest.raises(RuntimeError, match="centro indisponível"):
            await read_metadata(db, ["a001.ci"])
    finally:
        await db.rollback()
