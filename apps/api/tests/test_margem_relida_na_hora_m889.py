"""A Margem relida NA HORA e por inteiro depois de todo Incluir, Alterar, Tirar e brinde (M-889).

O pedido (14/12/2026): "todo incluir ou excluir passa pelo cálculo de margem". Até aqui o pedido
com linha decidida não era relido (16/10): a linha nova demorava até meia hora para aparecer na aba
Margem, a tirada ficava lá até o :15/:45, e a Aprovada que trocou de produto guardava para sempre o
código e o custo do antigo.

Aqui o `refresh_silent` é o de verdade; só a função pesada do banco é trocada por uma curta, que
lê o espelho do pedido (`_funcao_da_margem`). O que segura:

- depois do clique, sem esperar nada, o retrato tem as linhas e os custos de AGORA;
- os pinos não mudam: cada linha fica com a decisão e com quem decidiu;
- o brinde, o mesmo, está em `test_atendimento_brinde_davinci.py`.
"""

# ruff: noqa: F811 — `harry` e `_ambiente` são fixtures importadas do arquivo irmão
from __future__ import annotations

import contextlib

import pytest
from sqlalchemy import select, text, update

from app.models import BlingOrder
from app.services import pedido_alteracoes as svc
from app.services import verificar_margem as vm
from tests.test_pedido_alteracoes_incluir_tirar import (  # noqa: F401 — fixtures do arquivo irmão
    AZUL,
    NUMERO,
    ROSA,
    _ambiente,
    _chave_do_upsert,
    _incluir,
    _tirar,
    harry,
)
from tests.test_pedido_alterar_tirar_pelo_davinci import _montar, _trocar
from tests.test_pedido_incluir_pelo_davinci import KIT, _estoque, _leitura

# O de verdade, guardado antes de as fixtures trocarem por um gravador.
REFRESH_DE_VERDADE = vm.refresh_silent


@contextlib.asynccontextmanager
async def funcao_da_margem(db):
    """A `conciliacao_margens_for_bling_id` de mentira: uma linha por item do espelho, com o
    código, o custo e o pino que ele tem agora (a de verdade precisa de meia dúzia de tabelas)."""
    await db.execute(
        text(
            f"CREATE FUNCTION {vm.FN_FOR_BLING_ID}(b bigint) "  # noqa: S608 — nomes do módulo
            f"RETURNS SETOF {vm.SNAPSHOT_TABLE} LANGUAGE sql STABLE AS $$ "
            f"SELECT r.* FROM {vm.BLING_ORDERS_TABLE} bo, "
            f"LATERAL jsonb_populate_record(NULL::{vm.SNAPSHOT_TABLE}, jsonb_build_object("
            "  'bling_order_item_id', bo.id, 'pedido_bling', bo.numero, 'bling_id', bo.bling_id,"
            "  'sku', bo.item_codigo, 'situacao', bo.situacao, 'situacao_nome', 'Em aberto',"
            "  'bling_status_margem', bo.status, 'aprovado_por', bo.aprovado_por,"
            "  'verificado', bo.verificado, 'bling_custo_produtos', bo.preco_custo,"
            "  'item_proportion', 1)) r "
            "WHERE bo.bling_id = b AND bo.item_codigo IS NOT NULL $$"
        )
    )
    await db.commit()
    try:
        yield
    finally:
        await db.rollback()
        await db.execute(text(f"DROP FUNCTION IF EXISTS {vm.FN_FOR_BLING_ID}(bigint)"))
        await db.commit()


async def retrato(db, numero: str) -> dict[str, tuple]:
    """{código: (custo, decisão, quem decidiu)} na aba Margem."""
    linhas = await db.execute(
        text(
            "SELECT sku, bling_custo_produtos, bling_status_margem, aprovado_por "  # noqa: S608
            f"FROM {vm.SNAPSHOT_TABLE} WHERE pedido_bling = :n ORDER BY sku"
        ),
        {"n": numero},
    )
    return {sku: (float(c) if c is not None else None, st, por) for sku, c, st, por in linhas}


async def _custo(db, codigo: str) -> float | None:
    db.expire_all()
    c = await db.scalar(select(BlingOrder.preco_custo).where(BlingOrder.item_codigo == codigo))
    return float(c) if c is not None else None


@pytest.fixture(autouse=True)
async def _de_verdade(db, monkeypatch, _ambiente):
    monkeypatch.setattr(svc, "_incluir_pelo_bling", lambda: False)
    monkeypatch.setattr(vm, "refresh_silent", REFRESH_DE_VERDADE)
    _estoque(monkeypatch, _leitura())
    async with funcao_da_margem(db):
        yield


async def _pedido_com_a_rosa_aprovada(db, monkeypatch, harry):
    """O Rosa Aprovado por pessoa (custo 100), o Azul sem decisão (custo 90): como ficou na Margem
    na última leitura. Devolve o id de quem decidiu (a mesma pessoa do clique)."""
    pessoa = harry.id
    await _montar(db, monkeypatch, harry)
    await db.execute(update(BlingOrder).values(preco_custo=90, status=None))
    await db.execute(
        update(BlingOrder)
        .where(BlingOrder.item_codigo == ROSA)
        .values(preco_custo=100, status="Aprovado", aprovado_por=harry.id, verificado=True)
    )
    await db.commit()
    assert await vm.refresh_for_pedido(db, NUMERO, forcar=True) == 2
    antes = await retrato(db, NUMERO)
    assert antes == {AZUL: (90.0, None, None), ROSA: (100.0, "Aprovado", pessoa)}
    return pessoa


async def test_alterar_a_linha_aprovada_troca_o_codigo_e_o_custo_na_hora(
    client, db, harry, monkeypatch
):
    pessoa = await _pedido_com_a_rosa_aprovada(db, monkeypatch, harry)
    r = await _trocar(client, ROSA, KIT)
    assert r.status_code == 201, r.text
    agora = await retrato(db, NUMERO)
    custo = await _custo(db, KIT)
    assert custo != 100, "o custo do produto novo, não o do antigo"
    # A decisão da linha fica (o pino não foi pedido para cair); o Azul segue sem decisão.
    assert agora[KIT] == (custo, "Aprovado", pessoa)
    assert set(agora) == {AZUL, KIT} and agora[AZUL][1:] == (None, None)


async def test_incluir_num_pedido_decidido_aparece_na_hora(client, db, harry, monkeypatch):
    pessoa = await _pedido_com_a_rosa_aprovada(db, monkeypatch, harry)
    r = await _incluir(client, KIT)
    assert r.status_code == 201, r.text
    agora = await retrato(db, NUMERO)
    assert set(agora) == {AZUL, ROSA, KIT}
    assert agora[KIT] == (await _custo(db, KIT), "Aprovado", pessoa)
    assert agora[ROSA][1:] == ("Aprovado", pessoa) and agora[AZUL][1:] == (None, None)


async def test_tirar_num_pedido_decidido_some_na_hora(client, db, harry, monkeypatch):
    pessoa = await _pedido_com_a_rosa_aprovada(db, monkeypatch, harry)
    r = await _tirar(client, AZUL, ROSA)
    assert r.status_code == 201, r.text
    agora = await retrato(db, NUMERO)
    assert set(agora) == {ROSA}
    assert agora[ROSA][1:] == ("Aprovado", pessoa)


async def test_a_falha_da_releitura_nao_desfaz_a_alteracao(client, db, harry, monkeypatch):
    """Sem a função do banco, o retrato fica como estava e a alteração vale do mesmo jeito."""
    await _pedido_com_a_rosa_aprovada(db, monkeypatch, harry)
    antes = await retrato(db, NUMERO)
    await db.execute(text(f"DROP FUNCTION {vm.FN_FOR_BLING_ID}(bigint)"))
    await db.commit()
    r = await _trocar(client, ROSA, KIT)
    assert r.status_code == 201, r.text
    assert await retrato(db, NUMERO) == antes
    db.expire_all()
    codigos = (await db.execute(select(BlingOrder.item_codigo))).scalars().all()
    assert set(codigos) == {AZUL, KIT}
