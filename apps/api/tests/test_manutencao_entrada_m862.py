"""M-862 (14/12/2026) — Pedidos › Manutenção: a data e a hora em que a peça ENTROU em Manutenção
(`devolutions.manutencao_entrou_em`, migration 0648). Só dados FALSOS.

- gravada uma vez só, por todo caminho: criar e alterar pela Devolução (as rotas de verdade), a
  peça da janela do Pedidos (84677) e a mudança de situação; não muda depois (sair, voltar,
  finalizar, editar);
- a linha que já estava em Manutenção sem a data (criada na hora da troca do programa) fica com o
  `created_at`;
- a lista manda `entrada` (ISO, Brasília) e `data` segue sendo o dia da venda;
- a migration 0648: igual ao modelo, a carga com o `created_at` só nas linhas da lista, rodar de
  novo não muda nada, e desce.
O caminho do Salvar por peça de verdade está em test_devolucao_pecas_m834.py.
"""

# ruff: noqa: S608

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text, update

from app.models import Base, BlingOrder, Devolution, UserRole
from app.services import erp_acesso
from app.services.plataformas import RESERVA_PLATAFORMAS
from app.services.pricing import linhas_do_cadastro_leitura as leitura

ROTA = "/api/pedidos-venda/manutencao"


@pytest.fixture
async def harry(db, make_user, monkeypatch, auth_as):
    """Administrador liberado no ERP: o Pedidos inteiro e a Devolução."""
    from app.routers import pedido_manutencao as rota

    u = await make_user(role=UserRole.ADMIN, email=f"harry-{uuid4().hex[:6]}@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))

    async def _cadastro(session=None):
        return [dict(p) for p in RESERVA_PLATAFORMAS]

    async def _estoque(transport=None):
        return "Código;Descrição;Tipo;Situação;Custo inicial\ndg010;Uranyx F105;simple;active;1,00"

    monkeypatch.setattr(rota, "plataformas_do_cadastro", _cadastro)
    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _estoque)
    auth_as(u)
    return u


async def _linha(db, linha_id) -> Devolution:
    consulta = select(Devolution).where(Devolution.id == linha_id)
    return (await db.execute(consulta.execution_options(populate_existing=True))).scalar_one()


def _perto(v: datetime | None, de: datetime) -> bool:
    return v is not None and de - timedelta(seconds=5) <= v <= datetime.now(UTC)


async def test_criar_e_alterar_pela_devolucao_gravam_uma_vez_so(client, db, harry):
    antes = datetime.now(UTC)
    base = {
        "conta": "Shopee ATV",
        "sku": "dg010",
        "produtos": "Uranyx F105",
        "quantidade": 1,
        "link_abertura": "https://drive.example/video",
    }
    r = await client.post("/api/devolutions", json={**base, "condicao_produto": "Manutenção"})
    assert r.status_code == 201, r.text
    criada = await _linha(db, r.json()["id"])
    entrou = criada.manutencao_entrou_em
    assert _perto(entrou, antes)

    # Editar, sair e voltar: a data da primeira entrada fica.
    for mudanca in (
        {"tecnico": "Ozarias"},
        {"condicao_produto": "Extraviado", "custo_manutencao": 40.0},
        {"condicao_produto": "Manutenção"},
    ):
        p = await client.patch(f"/api/devolutions/{criada.id}", json=mudanca)
        assert p.status_code == 200, p.text
        assert (await _linha(db, criada.id)).manutencao_entrou_em == entrou

    # A que nasceu com outra condição só ganha a data quando passa a Manutenção.
    r = await client.post("/api/devolutions", json={**base, "condicao_produto": "Extraviado"})
    assert r.status_code == 201, r.text
    outra = await _linha(db, r.json()["id"])
    assert outra.manutencao_entrou_em is None
    # Lançada há 3 dias: a entrada é a hora da mudança, não a do lançamento.
    await db.execute(
        update(Devolution)
        .where(Devolution.id == outra.id)
        .values(created_at=antes - timedelta(days=3))
    )
    await db.commit()
    p = await client.patch(f"/api/devolutions/{outra.id}", json={"condicao_produto": "Manutenção"})
    assert p.status_code == 200, p.text
    assert _perto((await _linha(db, outra.id)).manutencao_entrou_em, antes)


async def test_peca_do_pedidos_grava_ao_entrar_em_84677_e_nao_ao_sair(db):
    antes = datetime.now(UTC)
    velho = antes - timedelta(days=10)
    nova = Devolution(conta="Shopee ATV", sku="dg010", peca_situacao_id=84677)
    aguardando = Devolution(conta="Shopee ATV", sku="dg010", peca_situacao_id=83957)
    aguardando.created_at = velho
    # A condição antiga escrita não vale quando a peça tem a situação dela.
    resolvida = Devolution(
        conta="Shopee ATV", sku="dg010", peca_situacao_id=545902, condicao_produto="Manutenção"
    )
    db.add_all([nova, aguardando, resolvida])
    await db.commit()
    assert _perto(nova.manutencao_entrou_em, antes)
    assert aguardando.manutencao_entrou_em is None and resolvida.manutencao_entrou_em is None

    aguardando = await _linha(db, aguardando.id)
    aguardando.peca_situacao_id = 84677
    await db.commit()
    entrou = aguardando.manutencao_entrou_em
    assert _perto(entrou, antes)
    aguardando.peca_situacao_id = 545902
    aguardando.manutencao_finalizada_em = datetime.now(UTC)
    await db.commit()
    assert (await _linha(db, aguardando.id)).manutencao_entrou_em == entrou


async def test_ja_estava_em_manutencao_sem_a_data_fica_com_o_created_at(db):
    """Criada pela versão anterior, entre a migração e a troca do programa: a próxima gravação põe
    o dia do lançamento (como a carga), não a hora da edição; também quando a linha antiga vira
    peça da parte B (condição → 84677)."""
    velho = datetime(2026, 12, 12, 22, 16, 40, tzinfo=UTC)
    a = Devolution(conta="Shopee ATV", sku="dg010", condicao_produto="Manutenção")
    b = Devolution(conta="Shopee ATV", sku="dg010", condicao_produto="Manutenção")
    db.add_all([a, b])
    await db.commit()
    ids = [a.id, b.id]
    await db.execute(update(Devolution).values(manutencao_entrou_em=None, created_at=velho))
    await db.commit()

    (await _linha(db, ids[0])).tecnico = "Bogota"
    await db.commit()
    (await _linha(db, ids[1])).peca_situacao_id = 84677
    await db.commit()

    for linha_id in ids:
        assert (await _linha(db, linha_id)).manutencao_entrou_em == velho


async def test_a_lista_manda_a_entrada_com_o_fuso_e_data_segue_o_dia_da_venda(client, db, harry):
    db.add(
        BlingOrder(
            bling_id=92,
            numero="313590",
            numeroloja="2612149ENTRADA",
            data=datetime(2026, 12, 8, 1, 30, tzinfo=UTC),  # 22:30 de 07/12 em Brasília
            item_index=0,
        )
    )
    d = Devolution(
        conta="Shopee ATV", sku="dg010", pedido_bling="313590", condicao_produto="Manutenção"
    )
    d.manutencao_entrou_em = datetime(2026, 12, 14, 2, 40, 5, tzinfo=UTC)
    d.created_at = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    sem = Devolution(conta="Shopee ATV", sku="dg010", condicao_produto="Manutenção")
    db.add_all([d, sem])
    await db.commit()
    await db.execute(
        update(Devolution)
        .where(Devolution.id == sem.id)
        .values(manutencao_entrou_em=None, created_at=datetime(2026, 12, 12, 22, 16, tzinfo=UTC))
    )
    await db.commit()

    r = await client.get(ROTA)

    assert r.status_code == 200, r.text
    itens = {i["id"]: i for i in r.json()["itens"]}
    assert (itens[str(d.id)]["entrada"], itens[str(d.id)]["data"]) == (
        "2026-12-13T23:40:05-03:00",
        "2026-12-07",
    )
    assert itens[str(sem.id)]["entrada"] == "2026-12-12T19:16:00-03:00"


# ================================================================ a migration 0648

_VERSOES = Path(__file__).resolve().parents[1] / "alembic/versions"


def _carregar():
    spec = importlib.util.spec_from_file_location(
        "migration_0648", _VERSOES / "0648_manutencao_entrada.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _coluna(db, schema: str) -> list[tuple]:
    r = await db.execute(
        text(
            "SELECT column_name, data_type, is_nullable, column_default"
            " FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name = 'devolutions' AND column_name = 'manutencao_entrou_em'"
        ),
        {"s": schema},
    )
    return [tuple(x) for x in r.all()]


async def _rodar(db, funcao):
    conn = await db.connection()

    def _na_conexao(c):
        with Operations.context(MigrationContext.configure(c)):
            return funcao(c)

    saida = await conn.run_sync(_na_conexao)
    await db.commit()
    return saida


async def test_migration_0648_carrega_as_da_lista_uma_vez_e_desce(db):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0648_manutencao_entrada",
        "0647_conferencia_pagamentos",
    )
    modelo = Base.metadata.schema
    r = f"{modelo}_m0648"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{r}".devolutions (id int PRIMARY KEY, condicao_produto text,'
            " peca_situacao_id int, manutencao_finalizada_em timestamptz,"
            " created_at timestamptz NOT NULL, updated_at timestamptz)"
        )
    )
    await db.execute(
        text(
            f'INSERT INTO "{r}".devolutions VALUES'
            " (1, 'Manutenção', NULL, NULL, '2026-12-12 22:16:40+00', NULL),"
            " (2, ' Manutenção ', NULL, '2026-12-13 10:00+00', '2026-12-01 10:00+00', NULL),"
            " (3, NULL, 84677, NULL, '2026-12-13 11:00+00', NULL),"
            " (4, NULL, 545902, '2026-12-13 12:00+00', '2026-12-10 12:00+00', NULL),"
            " (5, 'Novo', NULL, NULL, '2026-12-10 12:00+00', NULL),"
            " (6, NULL, 545902, NULL, '2026-12-10 12:00+00', NULL)"
        )
    )
    await db.commit()
    mod.SCHEMA = r

    async def _linhas():
        consulta = text(
            f'SELECT id, manutencao_entrou_em = created_at, updated_at FROM "{r}".devolutions'
            " ORDER BY id"
        )
        return [tuple(x) for x in (await db.execute(consulta)).all()]

    try:
        await _rodar(db, lambda _c: mod.upgrade())
        esperado = [("manutencao_entrou_em", "timestamp with time zone", "YES", None)]
        assert await _coluna(db, r) == await _coluna(db, modelo) == esperado
        # As 4 da lista com o created_at; as outras 2 sem nada.
        carregadas = [
            (1, True, None),
            (2, True, None),
            (3, True, None),
            (4, True, None),
            (5, None, None),
            (6, None, None),
        ]
        assert await _linhas() == carregadas
        # Rodar a carga de novo não muda nada, nem a data que o programa já gravou.
        await db.execute(
            text(
                f"UPDATE \"{r}\".devolutions SET manutencao_entrou_em = '2026-12-14 20:40+00'"
                " WHERE id = 3"
            )
        )
        await db.commit()
        assert await _rodar(db, mod.carregar) == 0
        assert [x[1] for x in await _linhas()] == [True, True, False, True, None, None]
        await _rodar(db, lambda _c: mod.downgrade())
        assert await _coluna(db, r) == []
        await _rodar(db, lambda _c: mod.upgrade())
        assert await _linhas() == carregadas
    finally:
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
