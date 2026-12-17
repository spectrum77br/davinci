# ruff: noqa: S608 — o schema é o do teste (conftest), não do usuário.
"""M-1011 (17/12/2026, Prévia 177, Fase 1, item 7): a situação do pedido dona no DaVinci.

`situacao_local.mudar` grava a marca, o espelho e a linha do histórico (origem DaVinci, com o `de`
certo) juntos: se uma falhar, nada fica. Com a marca, a releitura do pedido não desfaz a situação
do DaVinci (sem linha "Fora do DaVinci"); Cancelado e Verificar Cancelamento do Bling vencem e
apagam a marca; as peças da devolução vencem a marca. A varredura diária compara com a marca e a
rede de segurança pula o pedido com marca. Ninguém chama `mudar` nesta fase: com a tabela vazia
tudo é como hoje (os testes de sempre do upsert, do histórico e da rede passam sem mudança).
A migração 0684 sobe, desce e sobe. Nada de rede; só números de pedido inventados.
"""

from __future__ import annotations

import importlib.util
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text
from sqlalchemy.exc import DBAPIError
from structlog.testing import capture_logs

import app.db as _db
from app.models import BlingOrder, Integration, IntegrationPlatform, PedidoSituacaoLocal
from app.models.base import Base
from app.models.pedido_situacao import PedidoSituacaoHistorico
from app.security.cipher import encrypt_json
from app.services import bling_orders_daily_backfill as backfill
from app.services import bling_orders_safety_net as rede
from app.services import pedido_situacao_historico as psh
from app.services import situacao_local
from app.services.bling_orders import upsert_order

pytestmark = pytest.mark.asyncio

BID = 39911000001
NUMERO = "391101"
IDS = [BID + n for n in range(6)]


@pytest_asyncio.fixture(autouse=True)
async def _limpo(db):
    psh.limpar_memoria()
    await db.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_bling_orders_bling_id_item_index "
            "ON bling_orders (bling_id, item_index)"
        )
    )
    await db.commit()
    yield
    psh.limpar_memoria()
    await db.rollback()
    await db.execute(delete(PedidoSituacaoLocal))
    await db.execute(
        delete(PedidoSituacaoHistorico).where(PedidoSituacaoHistorico.bling_id.in_(IDS))
    )
    await db.execute(delete(BlingOrder).where(BlingOrder.bling_id.in_(IDS)))
    await db.commit()


async def _pedido(db, *, situacao: str = "6", bling_id: int = BID, numero: str = NUMERO) -> None:
    db.add(
        BlingOrder(
            id=uuid4(),
            bling_id=bling_id,
            item_index=0,
            numero=numero,
            situacao=situacao,
            item_codigo="b051.24",
            item_quantidade=1,
            itemvalor=304,
            data=datetime.now(UTC),
        )
    )
    await db.commit()


def _raw(situacao: int, *, bling_id: int = BID, numero: str = NUMERO) -> dict:
    return {
        "id": bling_id,
        "numero": numero,
        "situacao": {"id": situacao},
        "itens": [
            {
                "id": 1,
                "codigo": "b051.24",
                "quantidade": 1,
                "valor": "304.00",
                "produto": {"id": 10},
            }
        ],
    }


async def _linhas(db, bling_id: int = BID) -> list[tuple]:
    h = PedidoSituacaoHistorico
    rows = await db.execute(
        select(h.de_id, h.para_id, h.origem, h.usuario_nome, h.usuario_id, h.observacao)
        .where(h.bling_id == bling_id)
        .order_by(h.quando, h.id)
    )
    return [tuple(r) for r in rows]


async def _espelho(db, bling_id: int = BID) -> str | None:
    return await db.scalar(select(BlingOrder.situacao).where(BlingOrder.bling_id == bling_id))


async def _marca(db, bling_id: int = BID) -> int | None:
    db.expire_all()
    return await db.scalar(
        select(PedidoSituacaoLocal.situacao).where(PedidoSituacaoLocal.bling_id == bling_id)
    )


# ─────────────── mudar ───────────────


async def test_mudar_grava_marca_espelho_e_historico_com_o_de_certo(db, make_user):
    await _pedido(db, situacao="6")
    await db.execute(text("SET LOCAL lock_timeout = '7s'"))
    troca = await situacao_local.mudar(db, BID, 83955, "Robô da Troca", "sem estoque")
    assert await db.scalar(text("SHOW lock_timeout")) == "7s", "o de quem chama volta"
    await db.commit()
    assert (troca.de, troca.para, troca.gravou_historico) == (6, 83955, True)
    assert await _marca(db) == 83955 and await _espelho(db) == "83955"
    assert await _linhas(db) == [(6, 83955, "davinci", "Robô da Troca", None, "sem estoque")]
    lida = await situacao_local.ler(db, BID)
    assert (lida["situacao"], lida["usuario_nome"], lida["observacao"]) == (
        83955,
        "Robô da Troca",
        "sem estoque",
    )
    # O "de" seguinte é o último "para" do histórico, não o espelho (mesmo que ele divirja).
    await db.execute(
        text("UPDATE bling_orders SET situacao = '21' WHERE bling_id = :b"), {"b": BID}
    )
    await db.commit()
    pessoa = await make_user()
    troca = await situacao_local.mudar(db, BID, 9, pessoa.id)
    await db.commit()
    assert troca.de == 83955 and troca.usuario_id == pessoa.id
    assert (await _linhas(db))[-1][:3] == (83955, 9, "davinci")
    assert (await _linhas(db))[-1][4] == pessoa.id
    assert await _marca(db) == 9 and await _espelho(db) == "9"
    # Para a mesma situação: a marca fica dona, sem linha de 9 para 9.
    troca = await situacao_local.mudar(db, BID, 9, "Robô da NF")
    await db.commit()
    assert troca.gravou_historico is False and len(await _linhas(db)) == 2
    assert (await situacao_local.ler(db, BID))["usuario_nome"] == "Robô da NF"
    # Pedido fora do espelho e alvo inválido: nada gravado.
    with pytest.raises(LookupError):
        await situacao_local.mudar(db, BID + 5, 6)
    for ruim in (0, -1, True, "6"):
        with pytest.raises(ValueError):
            await situacao_local.mudar(db, BID, ruim)
    await db.commit()
    assert await situacao_local.ler(db, BID + 5) is None
    assert await situacao_local.ler(db, "x") is None


async def test_mudar_espera_a_trava_do_pedido_no_maximo_2s_e_nao_grava(db):
    """Outra transação com a trava do pedido (o histórico, o upsert): `mudar` desiste em ~2 s
    (ESPERA_TRAVA) com erro, sem gravar nada; quem chama desfaz a transação."""
    travado = BID + 4
    await _pedido(db, situacao="6", bling_id=travado, numero="391105")
    async with _db.SessionLocal() as outra:
        await outra.execute(psh._TRAVA, {"k": f"pedido_situacao:{travado}"})
        inicio = time.monotonic()
        with pytest.raises(DBAPIError):
            await situacao_local.mudar(db, travado, 83955, "Robô da Troca")
        espera = time.monotonic() - inicio
        await outra.rollback()
    await db.rollback()
    assert 1.5 <= espera < 8, espera
    assert await situacao_local.ler(db, travado) is None
    assert await _espelho(db, travado) == "6"
    assert await _linhas(db, travado) == []
    # Solta a trava: a mesma troca passa.
    await situacao_local.mudar(db, travado, 83955, "Robô da Troca")
    await db.commit()
    assert await _marca(db, travado) == 83955


async def test_mudar_com_datas_de_transicao_e_sem_commit(db):
    """As datas do espelho seguem as regras do adiantar_situacao (Aguardando Devolução carimba o
    dia de entrada) e `mudar` não faz commit: o rollback de quem chama desfaz tudo."""
    await _pedido(db, situacao="15")
    await situacao_local.mudar(db, BID, 83957)
    data = await db.scalar(
        select(BlingOrder.aguardando_devolucao_data).where(BlingOrder.bling_id == BID)
    )
    assert data is not None
    await db.rollback()
    assert await _marca(db) is None and await _espelho(db) == "15" and await _linhas(db) == []


async def test_erro_no_historico_desfaz_as_tres(db, monkeypatch):
    await _pedido(db, situacao="6")

    async def quebra(*a, **k):
        raise RuntimeError("histórico fora")

    monkeypatch.setattr(psh, "registrar_troca_local", quebra)
    with pytest.raises(RuntimeError, match="histórico fora"):
        await situacao_local.mudar(db, BID, 83955)
    # Mesmo que quem chama siga a transação e faça o commit, nada ficou.
    await db.commit()
    assert await _marca(db) is None and await _espelho(db) == "6" and await _linhas(db) == []
    # Um erro do banco (situação fora do bigint) também não deixa nada.
    monkeypatch.undo()
    with pytest.raises(Exception):  # noqa: B017 — o erro do banco, seja qual for o driver
        await situacao_local.mudar(db, BID, 2**63)
    await db.rollback()
    assert await _marca(db) is None and await _espelho(db) == "6"


# ─────────────── a releitura (upsert_order) ───────────────


async def test_marca_6_e_bling_83955_fica_6_sem_fora_do_davinci(db):
    await _pedido(db, situacao="83955")
    await situacao_local.mudar(db, BID, 6, "Robô da Margem")
    await db.commit()
    antes = await _linhas(db)
    with capture_logs() as logs:
        await upsert_order(db, _raw(83955))  # o Bling continua em Aguardando Cancelamento
        await db.commit()
    assert await _espelho(db) == "6" and await _marca(db) == 6
    assert await _linhas(db) == antes, "sem linha Fora do DaVinci"
    [log] = [x for x in logs if x["event"] == "bling_order_situacao_local_no_davinci"]
    assert (log["no_bling"], log["no_davinci"]) == ("83955", 6)
    # Releitura que concorda com a marca: nada de log nem linha.
    with capture_logs() as logs:
        await upsert_order(db, _raw(6))
        await db.commit()
    assert not [x for x in logs if x["event"].startswith("bling_order_situacao_local")]
    assert await _linhas(db) == antes and await _espelho(db) == "6"


@pytest.mark.parametrize("vence", [12, 83962])
async def test_bling_12_e_83962_vencem_e_apagam_a_marca(db, vence):
    await _pedido(db, situacao="83955")
    await situacao_local.mudar(db, BID, 6)
    await db.commit()
    await upsert_order(db, _raw(vence))
    await db.commit()
    assert await _espelho(db) == str(vence) and await _marca(db) is None
    assert (await _linhas(db))[-1][:4] == (6, vence, "fora", "Fora do DaVinci")
    # Sem a marca, a releitura seguinte segue o Bling como hoje.
    await upsert_order(db, _raw(9))
    await db.commit()
    assert await _espelho(db) == "9"


async def test_pedido_com_peca_segue_as_pecas_e_a_marca_fica(db, monkeypatch):
    from app.services import devolucao_pecas

    await _pedido(db, situacao="83957")
    await situacao_local.mudar(db, BID, 6)
    await db.commit()
    antes = await _linhas(db)

    async def pelas_pecas(session, numero, bling_id=None):
        return 83956  # Perdimento

    monkeypatch.setattr(devolucao_pecas, "situacao_pelas_pecas", pelas_pecas)
    await upsert_order(db, _raw(83955))
    await db.commit()
    assert await _espelho(db) == "83956" and await _marca(db) == 6
    assert await _linhas(db) == antes


async def test_sem_marca_a_releitura_e_a_de_hoje(db):
    await _pedido(db, situacao="6")
    await upsert_order(db, _raw(9))
    await db.commit()
    assert await _espelho(db) == "9"
    assert (await _linhas(db))[-1][:4] == (6, 9, "fora", "Fora do DaVinci")


# ─────────────── varredura diária e rede de segurança ───────────────


async def _integracao_bling(db, make_user) -> Integration:
    dono = await make_user()
    integ = Integration(
        user_id=dono.id,
        platform=IntegrationPlatform.BLING,
        name="Bling Teste",
        credentials=encrypt_json({"access_token": "t"}),
        status="active",
    )
    db.add(integ)
    await db.commit()
    return integ


async def test_varredura_diaria_pula_o_pedido_com_marca_e_lista_o_bling_em_12(
    db, make_user, monkeypatch
):
    await _integracao_bling(db, make_user)
    for n in range(4):
        await _pedido(db, situacao="6", bling_id=BID + n, numero=f"39110{n + 1}")
    for n in (0, 1):
        await situacao_local.mudar(db, BID + n, 6)
    await db.commit()
    no_bling = {0: 83955, 1: 12, 2: 9, 3: 6}

    class Cliente:
        async def iter_pedidos_vendas(self, **kw):
            for n, sit in no_bling.items():
                yield {"id": BID + n, "numero": f"39110{n + 1}", "situacao": {"id": sit}}

    async def cliente(session):
        return Cliente()

    monkeypatch.setattr(backfill, "_get_bling_client", cliente)
    candidatos, _ = await backfill.find_daily_backfill_candidates(db)
    # 0: marca 6 e Bling 83955 → o banco (6) bate com a marca: pula. 1: Bling em 12 → lista.
    # 2: sem marca, Bling 9 ≠ 6 → lista (como hoje). 3: sem marca, igual → pula.
    assert sorted(candidatos) == [BID + 1, BID + 2]


async def test_rede_de_seguranca_pula_o_pedido_com_marca(db, make_user):
    await _integracao_bling(db, make_user)
    for n in range(2):
        await _pedido(db, situacao="6", bling_id=BID + n, numero=f"39110{n + 1}")
    await situacao_local.mudar(db, BID, 6)
    await db.execute(
        text("UPDATE bling_orders SET updated_at = :t WHERE bling_id = ANY(:b)"),
        {"t": datetime.now(UTC) - timedelta(minutes=30), "b": [BID, BID + 1]},
    )
    await db.commit()
    ids = {bid for bid, _ in await rede.find_stale_order_ids(db)}
    assert BID + 1 in ids and BID not in ids


# ─────────────── a migração 0684 ───────────────

ARQUIVO_0684 = Path(__file__).parents[1] / "alembic/versions/0684_pedido_situacao_local.py"


def _carregar(arquivo: Path, nome: str):
    spec = importlib.util.spec_from_file_location(nome, arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _rodar(db, mod, passo: str) -> None:
    def rodar(conexao):
        with Operations.context(MigrationContext.configure(conexao)):
            getattr(mod, passo)()

    await (await db.connection()).run_sync(rodar)
    await db.commit()


async def _estrutura(db) -> tuple[list[tuple], list[tuple]]:
    s = Base.metadata.schema
    colunas = (
        await db.execute(
            text(
                "SELECT column_name, data_type, is_nullable, column_default"
                " FROM information_schema.columns WHERE table_schema = :s"
                " AND table_name = 'pedido_situacao_local' ORDER BY ordinal_position"
            ),
            {"s": s},
        )
    ).all()
    regras = (
        await db.execute(
            text(
                "SELECT conname, contype FROM pg_constraint"
                " WHERE conrelid = to_regclass(:t) ORDER BY conname"
            ),
            {"t": f'"{s}".pedido_situacao_local'},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname FROM pg_indexes WHERE schemaname = :s"
                " AND tablename = 'pedido_situacao_local' ORDER BY indexname"
            ),
            {"s": s},
        )
    ).all()
    return [tuple(c) for c in colunas], [tuple(r) for r in regras] + [tuple(i) for i in indices]


async def test_migration_0684_sobe_desce_e_sobe(db):
    mod = _carregar(ARQUIVO_0684, "m0684")
    assert (mod.revision, mod.down_revision) == (
        "0684_pedido_situacao_local",
        "0683_store_info_codigo_vinculo",
    )
    mod.SCHEMA = Base.metadata.schema
    do_model = await _estrutura(db)
    assert [c[0] for c in do_model[0]] == [
        "bling_id",
        "situacao",
        "usuario_id",
        "usuario_nome",
        "quando",
        "observacao",
    ]
    await _rodar(db, mod, "downgrade")
    try:
        assert await _estrutura(db) == ([], [])
        await _rodar(db, mod, "upgrade")  # sobe
        assert await _estrutura(db) == do_model, "igual ao model"
        await _rodar(db, mod, "downgrade")  # desce
        assert await _estrutura(db) == ([], [])
    finally:
        await _rodar(db, mod, "upgrade")  # e sobe de novo
    assert await _estrutura(db) == do_model
    assert await db.scalar(text("SELECT count(*) FROM pedido_situacao_local")) == 0, "nasce vazia"
