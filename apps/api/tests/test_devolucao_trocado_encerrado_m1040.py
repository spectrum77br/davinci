"""M-1040 (17/12/2026, aprovado pelo dono): a troca de SKU na devolução acabou.

- lançamento, correção de estoque e PATCH que MUDA a condição para "Trocado": 422 "A troca de
  código na devolução acabou." (nada é gravado nem vai ao Bling);
- a linha antiga Trocado segue editável nos outros campos (200);
- a linha antiga Trocado não dá mais entrada: `trocado_encerrado`, sem chamar o Bling e sem
  `limite` (o robô tenta no máximo mais uma vez e para, "falhou" com o aviso).
Bling de mentira (nunca chamado); nenhuma rede.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models import Devolution
from app.routers import devolutions as devolutions_router
from app.services import devolution_stock_return as dsr

pytestmark = pytest.mark.asyncio

MSG = "A troca de código na devolução acabou."
AVISO = "Linha antiga Trocado: o DaVinci não dá mais entrada nela. Lance à mão no Estoque."


def _perms() -> dict:
    return {"devolucoes": {"view": True, "edit": True, "delete": True}}


class _BlingProibido:
    """Qualquer chamada ao Bling é erro do teste."""

    def __getattr__(self, nome):
        raise AssertionError(f"o Bling não podia ser chamado ({nome})")


def _wire(monkeypatch) -> list[str]:
    chamadas: list[str] = []

    async def _client(_session):
        chamadas.append("cliente")
        return _BlingProibido()

    async def _situacao(_session, pedido, **_kw):
        return None

    monkeypatch.setattr(dsr, "_get_bling_client", _client)
    monkeypatch.setattr(devolutions_router, "apply_order_situacao", _situacao)
    monkeypatch.setattr(dsr, "apply_order_situacao", _situacao)
    return chamadas


def _body(**kw) -> dict:
    body = {
        "pedido_bling": f"31{uuid4().hex[:4]}",
        "conta": "Shopee KFA",
        "sku": "x020.sp",
        "produtos": "Produto teste",
        "custo_produto": 18.9,
        "condicao_produto": "Novo",
        "devolver_estoque": True,
        "estoque_destino_sku": "x020.sp",
        "quantidade": 1,
    }
    body.update(kw)
    return body


async def _linha_antiga(db, **kw) -> Devolution:
    campos = {
        "pedido_bling": f"30{uuid4().hex[:4]}",
        "conta": "Shopee KFA",
        "sku": "x020.sp",
        "produtos": "Produto teste",
        "condicao_produto": "Trocado",
        "troca_condicao": "Novo",
        "devolver_estoque": True,
        "quantidade": 1,
    }
    campos.update(kw)
    row = Devolution(**campos)
    db.add(row)
    await db.commit()
    return row


async def _total(db) -> int:
    return await db.scalar(select(func.count()).select_from(Devolution))


# ── a API recusa a condição NOVA "Trocado" ─────────────────────────────────


async def test_lancamento_trocado_422_sem_gravar(client, db, make_user, auth_as, monkeypatch):
    auth_as(await make_user(permissions=_perms()))
    chamadas = _wire(monkeypatch)
    antes = await _total(db)
    r = await client.post(
        "/api/devolutions",
        json=_body(condicao_produto="Trocado", troca_sku="dg020.ci", troca_condicao="Usado"),
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {"code": "troca_encerrada", "message": MSG}
    assert await _total(db) == antes
    assert chamadas == []


async def test_correcao_de_estoque_trocado_422(client, make_user, auth_as, monkeypatch):
    auth_as(await make_user(permissions=_perms()))
    chamadas = _wire(monkeypatch)
    r = await client.post(
        "/api/devolutions/stock-correction",
        json={"sku": "x020.sp", "condicao_produto": "Trocado", "troca_condicao": "Novo"},
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["message"] == MSG
    assert chamadas == []


async def test_patch_que_muda_para_trocado_422(client, db, make_user, auth_as, monkeypatch):
    auth_as(await make_user(permissions=_perms()))
    chamadas = _wire(monkeypatch)
    row = await _linha_antiga(db, condicao_produto="Extraviado", devolver_estoque=False)
    r = await client.patch(f"/api/devolutions/{row.id}", json={"condicao_produto": "Trocado"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] == "troca_encerrada"
    await db.refresh(row)
    assert row.condicao_produto == "Extraviado"
    assert chamadas == []


async def test_patch_de_outro_campo_na_trocado_antiga_200(
    client, db, make_user, auth_as, monkeypatch
):
    auth_as(await make_user(permissions=_perms()))
    chamadas = _wire(monkeypatch)
    row = await _linha_antiga(db, estoque_status=dsr.ESTOQUE_OK)
    # A tela manda a condição de novo (igual à salva): não é "mudar para Trocado".
    r = await client.patch(
        f"/api/devolutions/{row.id}",
        json={"observacao": "caixa amassada", "condicao_produto": "Trocado"},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["observacao"] == "caixa amassada"
    assert out["condicao_produto"] == "Trocado"
    assert out["troca_condicao"] == "Novo"
    assert "troca_sku" not in out
    # O status de estoque da linha antiga não se perde (Trocado segue no gatilho do estoque).
    assert out["estoque_status"] == "ok"
    assert chamadas == []


# ── a linha antiga não dá mais entrada ─────────────────────────────────────


async def test_entrada_da_trocado_antiga_encerrada_sem_bling(db, monkeypatch):
    chamadas = _wire(monkeypatch)
    row = Devolution(
        conta="Correção de Estoque",
        sku="f105.ci",
        condicao_produto="Trocado",
        troca_condicao="Usado",
        quantidade=1,
        estoque_nova_tag="-",
    )
    sr = await dsr.return_product_to_bling_stock(db, row)
    assert sr is not None
    assert sr["ok"] is False and sr["action"] == "trocado_encerrado"
    assert sr["message"] == AVISO
    assert not sr.get("limite")
    assert chamadas == []
    # E a regra comum (Conferência, Manutenção do Pedidos): sem entrada.
    assert dsr.sku_e_condicao_efetivos(row) is None


async def test_robo_tenta_no_maximo_mais_uma_vez_e_para(db, monkeypatch):
    chamadas = _wire(monkeypatch)
    row = await _linha_antiga(
        db,
        estoque_status=dsr.ESTOQUE_FALHOU,
        estoque_conferir_action=dsr.ESTOQUE_AUTO,
        estoque_auto_tentativas=0,
        estoque_tentativa_at=datetime.now(UTC) - timedelta(hours=1),
        estoque_erro="O Bling estava sobrecarregado (limite de chamadas).",
    )
    futuro = datetime.now(UTC) + timedelta(hours=1)
    res = await dsr.retentar_entradas_recusadas(db, agora=futuro)
    assert res == {"tentadas": 1, "entraram": 0}
    await db.refresh(row)
    assert row.estoque_status == dsr.ESTOQUE_FALHOU
    assert row.estoque_erro == AVISO
    assert row.estoque_conferir_action is None  # o robô não tenta de novo sozinho
    assert row.estoque_mov_bling_id is None
    # Nas próximas rodadas, nada.
    res = await dsr.retentar_entradas_recusadas(db, agora=futuro + timedelta(days=1))
    assert res == {"tentadas": 0, "entraram": 0}
    assert chamadas == []


# ── a migration 0697 ───────────────────────────────────────────────────────


async def test_migracao_0697_tira_a_coluna_e_o_downgrade_recria_vazia(db):
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text

    from tests.conftest import TEST_SCHEMA

    caminho = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "0697_devolucao_sem_troca_sku.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0697", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = TEST_SCHEMA
    assert mod.down_revision == "0696_estoque_sem_dia_finalizado"

    async def _rodar(passo: str) -> None:
        def _executar(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, passo)()

        conn = await db.connection()
        await conn.run_sync(_executar)
        await db.commit()

    async def _tem_coluna() -> bool:
        return bool(
            await db.scalar(
                text(
                    "SELECT count(*) FROM information_schema.columns WHERE table_schema = :s "
                    "AND table_name = 'devolutions' AND column_name = 'troca_sku'"
                ),
                {"s": TEST_SCHEMA},
            )
        )

    assert not await _tem_coluna()  # o schema de teste nasce do model, sem ela
    await _rodar("downgrade")
    try:
        assert await _tem_coluna()
        contar = f'SELECT count(troca_sku) FROM "{TEST_SCHEMA}".devolutions'  # noqa: S608
        assert await db.scalar(text(contar)) == 0
    finally:
        await db.rollback()
        await _rodar("upgrade")
    assert not await _tem_coluna()
    await _rodar("upgrade")  # IF EXISTS: rodar de novo não quebra
