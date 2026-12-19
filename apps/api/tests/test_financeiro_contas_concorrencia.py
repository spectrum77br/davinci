"""Operações de duas pessoas na mesma conta, na ordem em que chegam ao banco.

M-727 (10/12/2026): Financeiro › Contas (Pagar e Receber numa tabela só, financeiro_contas), no
lugar de /api/faturas e /api/financeiro/contas-a-receber."""

import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text

from app.models import Company, UserRole
from app.models.centro_custo import CentroCusto
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from tests import financeiro_categoria_apoio as cat_apoio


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
@pytest.mark.parametrize(("tipo", "papel"), [("pagar", "fornecedor"), ("receber", "cliente")])
async def test_editar_excluir_e_repetir_exclusao(db, client, auth_as, make_user, tipo, papel):
    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(FinanceiroAgente))
    await db.execute(
        delete(FinanceiroCategoria).where(FinanceiroCategoria.nome == "Teste concorrência")
    )
    agente = FinanceiroAgente(papel=papel, nome="Agente teste")
    # M-1102: a conta incluída à mão pede Empresa e Categoria; M-1120: a Pagar, o Centro de custo.
    empresa = Company(razao_social="EMPRESA TESTE LTDA", apelido=f"conc-{uuid4().hex[:6]}")
    categoria = FinanceiroCategoria(
        nome="Teste concorrência", tipo_id=await cat_apoio.tipo_id(db, "fora_resultado")
    )
    centro = CentroCusto(nome=f"Centro concorrência {uuid4().hex[:6]}")
    db.add_all([agente, empresa, categoria, centro])
    await db.commit()
    rota = f"/api/financeiro/contas/{tipo}"
    modelo = FinanceiroConta
    dados = {
        "agente_id": str(agente.id),
        "company_id": str(empresa.id),
        "categoria_id": str(categoria.id),
        "centro_custo_id": str(centro.id),
        "vencimento": "2030-01-01",
        "valor": "2.09",
    }
    edicao = {"observacao": "Observação atualizada"}
    lote = "excluir-varios"
    admin = await make_user(role=UserRole.ADMIN)
    db.expunge(
        admin
    )  # o rollback daqui não pode vencer o usuário dos pedidos, que no site é de cada um
    auth_as(admin)
    criada = await client.post(rota, json=dados)
    assert criada.status_code == 201
    uid = criada.json()[0]["id"]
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
    assert repetida.status_code == 200
    # O excluir e o "excluir vários" esperam pela mesma linha. A edição grava uma versão nova dela,
    # e daí o Postgres não garante quem dos dois a pega primeiro: quem pegar apaga, e o outro não
    # acha a conta. As duas ordens valem; a conta sai UMA vez só e nada dá erro.
    excluidos = [str(i) for i in repetida.json()["excluidos"]]
    recusados = [item["id"] for item in repetida.json()["recusados"]]
    if removida.status_code == 204:
        assert (excluidos, recusados) == ([], [uid])
    else:
        assert removida.status_code == 404
        assert (excluidos, recusados) == ([uid], [])
    assert all(item["id"] != uid for item in (await client.get(rota)).json())
