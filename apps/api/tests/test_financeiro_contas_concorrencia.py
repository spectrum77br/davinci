"""Operações de duas pessoas na mesma conta, na ordem em que chegam ao banco."""

import asyncio

import pytest
from sqlalchemy import select, text

from app.models import ContaAReceber, Fatura, UserRole
from app.security.senha_extra import fazer_token


async def esperar_fila(db, quantidade):
    # A transação do teste segura a linha. Contamos todos os processos que
    # esperam por ela, inclusive os que aguardam atrás de outro solicitante.
    consulta = text("""
        WITH RECURSIVE bloqueados(pid) AS (
            SELECT pg_backend_pid()
            UNION
            SELECT a.pid FROM pg_stat_activity a
            JOIN bloqueados b ON b.pid = ANY(pg_blocking_pids(a.pid))
        )
        SELECT count(*) - 1 FROM bloqueados
    """)
    async with asyncio.timeout(8):
        while True:
            await db.execute(text("SELECT pg_stat_clear_snapshot()"))
            if await db.scalar(consulta) >= quantidade:
                return
            await asyncio.sleep(0.02)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rota", "modelo", "dados", "edicao", "lote"),
    [
        (
            "/api/faturas", Fatura,
            {"servico": "Fatura teste", "data_vencimento": "2030-01-01", "valor": "2.09"},
            {"plano": "Plano atualizado"}, "excluir-varios",
        ),
        (
            "/api/financeiro/contas-a-receber", ContaAReceber,
            {"descricao": "Conta teste", "vencimento": "2030-01-01", "valor": "2.09"},
            {"pagador": "Pagador atualizado"}, "excluir-varias",
        ),
    ],
)
async def test_editar_excluir_e_repetir_exclusao(
    db, client, auth_as, make_user, rota, modelo, dados, edicao, lote
):
    auth_as(await make_user(role=UserRole.ADMIN))
    client.headers["X-Valuation-Token"] = fazer_token("valuation")[0]
    criada = await client.post(rota, json=dados)
    assert criada.status_code == 201
    uid = criada.json()["id"]
    destino = f"{rota}/{uid}"
    await db.execute(select(modelo.id).where(modelo.id == uid).with_for_update())
    operacoes = []
    try:
        operacoes.append(asyncio.create_task(client.patch(destino, json=edicao)))
        await esperar_fila(db, 1)
        operacoes.append(asyncio.create_task(client.delete(destino)))
        await esperar_fila(db, 2)
        operacoes.append(asyncio.create_task(client.post(f"{rota}/{lote}", json={"ids": [uid]})))
        await esperar_fila(db, 3)
    finally:
        await db.rollback()
        resultados = await asyncio.gather(*operacoes, return_exceptions=True)

    alterada, removida, repetida = resultados
    assert alterada.status_code == 200
    assert edicao.items() <= alterada.json().items()
    assert removida.status_code == 204
    assert repetida.status_code == 200
    assert repetida.json()["excluidos"] == []
    assert [item["id"] for item in repetida.json()["recusados"]] == [uid]
    assert all(item["id"] != uid for item in (await client.get(rota)).json())
