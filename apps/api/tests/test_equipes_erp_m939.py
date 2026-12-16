# ruff: noqa: S608, F811 — o schema é o do teste (conftest); `erp` é a fixture importada.
"""M-939 (Prévia 165, 15/12/2026): a equipe nova do cadastro, do banco até as telas do ERP.

A leitura é a de verdade: o `reference.sql` inteiro e o `teams_of` no Postgres de teste, a cópia no
SQLite de um ERP de verdade, atrás do portão (como em test_pedidos_consulta.py). Com a equipe 4
"Norte" no cadastro e uma conta dela, a pessoa da 104 vê só o dela em Operação › Pedidos e em
Estoque › Anúncios, e o "Por conta" do Atualizar diz a equipe 4. Só dados inventados; nenhuma rede.
"""

from __future__ import annotations

import json
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local import quem_fez, store_sales_filtros
from app.erp_local import reference as erp_reference
from app.erp_local.core import ERPError
from app.models import Integration, IntegrationPlatform, StoreInfo, UserRole
from app.models.equipe import Equipe
from app.services import estoque_movimentacao, pedidos_consulta
from tests.conftest import TEST_SCHEMA
from tests.test_pedidos_consulta import MALAS, PI, erp, exemplo, numeros  # noqa: F401

pytestmark = pytest.mark.asyncio

VER = {"erp_pedidos": {"view": True}, "produtos": {"view": True}}


async def _copiar(db, base) -> dict:
    """A cópia de leitura, como o LocalReference a faz: reference.sql e teams_of na mesma
    transação, que não grava."""
    sql = erp_reference.reference_query().replace("davinci.", f'"{TEST_SCHEMA}".')
    async with AsyncSession(db.bind) as leitura:
        conexao = await leitura.connection()
        await conexao.exec_driver_sql("SET TRANSACTION READ ONLY")
        valor = (await conexao.exec_driver_sql(sql)).scalar_one()
        dados = json.loads(valor) if isinstance(valor, str) else valor
        assert dados["teams"] == []
        dados["teams"] = await erp_reference.teams_of(leitura)
        await leitura.rollback()
    dados = erp_reference.validate_reference(dados)
    erp_reference.ReferenceStore(base).replace(dados)
    store_sales_filtros.forget()
    return dados


@pytest.fixture
async def norte(db, make_user, monkeypatch, erp):
    """A equipe 4 "Norte", com a conta vortan; a marquezini é da equipe 1 e a kfa, de nenhuma."""
    dono = await make_user(role=UserRole.ADMIN)
    dono.name = "Ana Inventada"
    db.add(Equipe(id=104, numero=4, nome="Norte"))
    for iid, plataforma, nome, equipe in (
        (exemplo.VORTAN, "shopee", "vortan", 4),
        (exemplo.MARQUEZINI, "ml", "marquezini", 1),
        (exemplo.SEM_EQUIPE, "shopee", "kfa", None),
    ):
        db.add(
            Integration(
                id=UUID(iid),
                user_id=dono.id,
                platform=IntegrationPlatform(plataforma),
                name=nome,
                credentials=b"x",
            )
        )
        await db.flush()
        db.add(
            StoreInfo(
                user_id=dono.id,
                platform=plataforma,
                account_name=nome,
                integration_id=UUID(iid),
                sales_team=None if equipe is None else 100 + equipe,
                # O banco só aceita 1, 2 e 3 nesta coluna até a 0659 (M-921).
                commercial_team=equipe if equipe in (1, 2, 3) else None,
            )
        )
    await db.commit()
    monkeypatch.setattr(estoque_movimentacao, "_TRANSPORTE_ERP", pedidos_consulta._TRANSPORTE_ERP)
    return dono


async def test_a_copia_traz_o_cadastro_e_a_conta_da_equipe_nova(db, erp, norte):
    dados = await _copiar(db, erp)
    assert dados["equipes"] == [
        {"id": "1", "nome": "Equipe 1"},
        {"id": "2", "nome": "Equipe 2"},
        {"id": "3", "nome": "Equipe 3"},
        {"id": "4", "nome": "Norte"},
    ]
    assert {t["id"]: t["team"] for t in dados["teams"]} == {
        exemplo.VORTAN: "4",
        exemplo.MARQUEZINI: "1",
    }


async def test_a_pessoa_da_equipe_nova_le_os_pedidos_dela(
    db, client, make_user, auth_as, erp, norte
):
    await _copiar(db, erp)
    pessoa = await make_user(role=UserRole.USER, permissions=VER)
    pessoa.sales_teams, pessoa.stock_tags = [104], ["pi", "mala"]
    await db.commit()
    auth_as(pessoa)
    r = await client.post("/api/pedidos-consulta/lista", json={})
    assert numeros(r) == [PI]
    assert r.json()["opcoes"]["equipes"] == ["4"]
    assert {"id": "4", "nome": "Norte"} in r.json()["equipes_cadastro"]
    # O filtro continua pelo número; o de outra equipe não abre nada.
    r = await client.post("/api/pedidos-consulta/lista", json={"equipes": ["4"]})
    assert numeros(r) == [PI]
    r = await client.post("/api/pedidos-consulta/lista", json={"equipes": ["1"]})
    assert numeros(r) == []


async def test_anuncios_e_o_por_conta_com_a_equipe_nova(db, client, make_user, auth_as, erp, norte):
    await _copiar(db, erp)
    pessoa = await make_user(role=UserRole.USER, permissions=VER)
    pessoa.sales_teams = [104]
    await db.commit()
    auth_as(pessoa)
    for pedido in ("", "?equipe=4", "?equipe=1"):
        r = await client.get(f"/api/estoque-anuncios/lista{pedido}")
        assert r.status_code == 200, r.text
        assert r.json()["equipes"] == ["4"], pedido
        assert {"id": "4", "nome": "Norte"} in r.json()["equipes_cadastro"]
    auth_as(norte)
    r = await client.get("/api/estoque-anuncios/lista?equipe=4")
    assert r.status_code == 200, r.text
    assert r.json()["equipes"] == ["1", "2", "3", "4"]
    r = await client.get("/api/anuncios/atualizar-contas/contas")
    assert r.status_code == 200, r.text
    assert {c["conta"]: c["equipe"] for c in r.json()["contas"]} == {
        "kfa": None,
        "marquezini": "1",
        "vortan": "4",
    }


async def test_renomear_a_equipe_chega_na_copia_seguinte(db, client, auth_as, erp, norte):
    await _copiar(db, erp)
    await db.execute(text("UPDATE equipes SET nome='África' WHERE id=101"))
    await db.commit()
    dados = await _copiar(db, erp)
    with erp.connection() as con:
        r = store_sales_filtros.lista(con, {"equipes": ["1"]})
    assert [e["nome"] for e in r["equipes_cadastro"]] == ["África", "Equipe 2", "Equipe 3", "Norte"]
    assert [s["number"] for s in r["items"]] == [MALAS]
    assert {t["team"] for t in dados["teams"]} == {"1", "4"}


async def test_m957_os_usuarios_vem_com_a_chave_o_nome_e_mais_nada(db, erp, norte):
    """Com a pessoa na cópia, o ERP mostra o nome de quem corrigiu o pedido (a tabela guarda o
    e-mail); a rota de leitura por área não entrega a lista."""
    dados = await _copiar(db, erp)
    (ana,) = [u for u in dados["usuarios"] if u["id"] == str(norte.id)]
    assert ana == {
        "id": str(norte.id),
        "open_id": norte.open_id,
        "email": norte.email,
        "nome": "Ana Inventada",
        "ativo": True,
    }
    with erp.connection() as con:
        quem = quem_fez.tradutor(con)
        assert [quem(norte.email), quem(str(norte.id)), quem("outra@exemplo.test")] == [
            "Ana Inventada",
            "Ana Inventada",
            "—",
        ]
    with pytest.raises(ERPError):
        erp_reference.ReferenceStore(erp).rows("usuarios")
