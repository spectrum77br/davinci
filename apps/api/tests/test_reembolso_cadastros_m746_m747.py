"""M-746 e M-747 (Prévia 142, Partes A e B): os tipos de reembolso de Cadastros › Pedidos ›
Reembolso e os dados de pagamento do Fornecedor em Cadastros › Financeiro (com os 4 clientes das
plataformas). A migration 0614 roda de verdade no schema de teste (desce e sobe)."""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.config import get_settings
from app.models import UserRole
from app.models.financeiro_contas import FinanceiroAgente
from app.models.reembolso import TIPOS_INICIAIS, ReembolsoTipo
from app.routers.reembolso_tipos import chave_az
from app.services import financeiro_agentes as regras

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic/versions/0614_reembolso_tipos_pagamento_fornecedor.py"
REVISAO = "0614_reembolso_tipos_pagamento_fornecedor"
FORN = "/api/financeiro/agentes/fornecedor"
CLI = "/api/financeiro/agentes/cliente"
TIPOS = "/api/reembolso-tipos"
CNPJ = "11.222.333/0001-81"
CPF = "111.444.777-35"
V = {"view": True, "edit": False, "delete": False}


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0614", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ a migration 0614


def test_0614_na_corrente_com_uma_ponta_so():
    mod = _carregar()
    assert mod.revision == REVISAO
    assert mod.down_revision == "0613_pedido_item_local"
    # Os 5 tipos do dono, já em A–Z, e as 4 plataformas das contas a receber.
    assert (
        mod.TIPOS
        == TIPOS_INICIAIS
        == ("Cliente", "Extraviado", "Logística", "Manutenção", "Sucata")
    )
    assert mod.PLATAFORMAS == ("Amazon", "Mercado Livre", "Shopee", "TikTok Shop")
    assert mod.CAMPOS_PAGAMENTO == regras.CAMPOS_PAGAMENTO
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    pontas = roteiro.get_heads()
    assert len(pontas) == 1, pontas
    assert REVISAO in {r.revision for r in roteiro.walk_revisions("base", pontas[0])}


@pytest.mark.asyncio
async def test_0614_desce_e_sobe_com_a_carga(db):
    mod = _carregar()
    schema = get_settings().database_schema
    mod.SCHEMA = schema

    def _rodar(conn, funcao):
        with Operations.context(MigrationContext.configure(conn)):
            funcao()

    async def colunas() -> set[str]:
        linhas = await db.execute(
            text(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_schema = :s AND table_name = 'financeiro_agentes'"
            ),
            {"s": schema},
        )
        return {c for (c,) in linhas}

    async def tem_tabela() -> bool:
        return bool(
            await db.scalar(
                text(
                    "SELECT 1 FROM information_schema.tables"
                    " WHERE table_schema = :s AND table_name = 'reembolso_tipos'"
                ),
                {"s": schema},
            )
        )

    async def _passo(funcao) -> None:
        # Cada passo fecha a sua transação: o rollback das recusas abaixo não desfaz a migration.
        conn = await db.connection()
        await conn.run_sync(_rodar, funcao)
        await db.commit()

    # A 0615 (a tabela `reembolsos`, que aponta para os tipos) desce antes e sobe depois.
    spec = importlib.util.spec_from_file_location(
        "migration_0615", _RAIZ / "alembic/versions/0615_reembolsos.py"
    )
    depois = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(depois)
    depois.SCHEMA = schema
    await _passo(depois.downgrade)
    await _passo(mod.downgrade)
    assert not await tem_tabela()
    assert not set(mod.CAMPOS_PAGAMENTO) & await colunas()
    # Um cliente que já existia com o nome de uma plataforma (outra caixa) fica como está.
    await db.execute(
        text(
            "INSERT INTO financeiro_agentes (id, papel, nome, origem)"
            " VALUES (gen_random_uuid(), 'cliente', 'shopee', 'carga_m726')"
        )
    )
    await db.commit()
    await _passo(mod.upgrade)
    await _passo(depois.upgrade)
    assert await tem_tabela()
    assert set(mod.CAMPOS_PAGAMENTO) <= await colunas()
    nomes = [n for (n,) in await db.execute(text("SELECT nome FROM reembolso_tipos"))]
    assert sorted(nomes, key=chave_az) == list(TIPOS_INICIAIS)
    clientes = (
        await db.execute(
            text(
                "SELECT nome, origem, documento, forma_pagamento FROM financeiro_agentes"
                " WHERE papel = 'cliente' ORDER BY lower(nome)"
            )
        )
    ).all()
    assert [tuple(c) for c in clientes] == [
        ("Amazon", "carga_m747", None, None),
        ("Mercado Livre", "carga_m747", None, None),
        ("shopee", "carga_m726", None, None),
        ("TikTok Shop", "carga_m747", None, None),
    ]
    # O nome não se repete (sem olhar a caixa) e a Forma só aceita as duas.
    with pytest.raises(Exception, match="uq_reembolso_tipos_nome"):
        await db.execute(text("INSERT INTO reembolso_tipos (nome) VALUES ('sucata')"))
    await db.rollback()
    with pytest.raises(Exception, match="forma_pagamento_valida"):
        await db.execute(
            text("UPDATE financeiro_agentes SET forma_pagamento = 'boleto' WHERE nome = 'Amazon'")
        )
    await db.rollback()
    # A volta tira só o que a carga criou e não está em uso; subir de novo não duplica.
    await db.execute(
        text(
            "INSERT INTO financeiro_contas (id, tipo, agente_id, vencimento, valor)"
            " SELECT gen_random_uuid(), 'receber', id, current_date, 10"
            " FROM financeiro_agentes WHERE nome = 'Amazon'"
        )
    )
    await db.commit()
    await _passo(depois.downgrade)
    await _passo(mod.downgrade)
    restam = [
        n for (n,) in await db.execute(text("SELECT nome FROM financeiro_agentes ORDER BY 1"))
    ]
    assert restam == ["Amazon", "shopee"]
    await _passo(mod.upgrade)
    await _passo(depois.upgrade)
    total = await db.scalar(text("SELECT count(*) FROM financeiro_agentes WHERE papel = 'cliente'"))
    assert total == 4
    # A coluna da 0634 e a origem "chamado" da 0636, que vêm depois na corrente: sem elas, os testes
    # que rodam depois deste no mesmo schema não gravam.
    tabela = f'"{schema}".reembolsos'
    for sql in (
        f"ALTER TABLE {tabela} ADD COLUMN IF NOT EXISTS situacao_id bigint",
        f"ALTER TABLE {tabela} DROP CONSTRAINT IF EXISTS ck_reembolsos_origem_valida",
        f"ALTER TABLE {tabela} ADD CONSTRAINT ck_reembolsos_origem_valida CHECK (origem IN"
        " ('tela', 'migrado', 'manutencao', 'garantia', 'automatico', 'chamado'))",
    ):
        await db.execute(text(sql))
    await db.commit()


# ------------------------------------------------------------------ M-746: os tipos


def test_a_z_sem_acento_nem_maiuscula():
    nomes = ["Sucata", "manutenção", "Logística", "Extraviado", "cliente"]
    assert sorted(nomes, key=chave_az) == [
        "cliente",
        "Extraviado",
        "Logística",
        "manutenção",
        "Sucata",
    ]


@pytest.mark.asyncio
async def test_tipos_em_a_z_e_quem_ve(client, db, make_user, auth_as):
    for nome in ("Sucata", "Manutenção", "Logística", "Extraviado", "Cliente"):
        db.add(ReembolsoTipo(nome=nome))
    await db.commit()
    # Vê quem vê os Cadastros vizinhos (cadastro_produtos); sem a permissão, 403.
    auth_as(await make_user(permissions={"cadastro_produtos": V}))
    r = await client.get(TIPOS)
    assert r.status_code == 200, r.text
    tipos = r.json()["tipos"]
    assert [t["nome"] for t in tipos] == list(TIPOS_INICIAIS)
    assert all(t["id"] for t in tipos)
    auth_as(await make_user(permissions={}))
    assert (await client.get(TIPOS)).status_code == 403
    # Só de ver: não há rota que grave.
    auth_as(await make_user(role=UserRole.ADMIN))
    assert (await client.post(TIPOS, json={"nome": "Outro"})).status_code == 405


# ------------------------------------------------------------------ M-747: dados de pagamento


def test_pagamento_limpo_so_o_que_vale_na_forma():
    tudo = {"chave_pix": "a@b.com", "banco": "Itaú", "agencia": "0001", "conta": "12345-6"}
    assert regras.pagamento_limpo({"forma_pagamento": "pix", **tudo}) == {
        "forma_pagamento": "pix",
        "chave_pix": "a@b.com",
        "banco": None,
        "agencia": None,
        "conta": None,
    }
    assert regras.pagamento_limpo({"forma_pagamento": "transferencia", **tudo}) == {
        "forma_pagamento": "transferencia",
        "chave_pix": None,
        "banco": "Itaú",
        "agencia": "0001",
        "conta": "12345-6",
    }
    # Sem Forma, nenhum campo de pagamento fica gravado.
    assert set(regras.pagamento_limpo(tudo).values()) == {None}


def test_regra_com_dados_de_pagamento():
    def com(**campos) -> bool:
        return FinanceiroAgente(papel="fornecedor", nome="X", **campos).com_dados_de_pagamento

    pix = {"documento": "11222333000181", "forma_pagamento": "pix", "chave_pix": "a@b.com"}
    ted = {
        "documento": "11144477735",
        "forma_pagamento": "transferencia",
        "banco": "Itaú",
        "agencia": "0001",
        "conta": "12345-6",
    }
    assert com(**pix) and com(**ted)
    # Falta o CPF/CNPJ, a Forma, a Chave PIX ou um dos três da Transferência: não tem.
    assert not com()
    assert not com(**{**pix, "documento": None})
    assert not com(**{**pix, "chave_pix": None})
    assert not com(**{**pix, "forma_pagamento": None})
    for falta in ("banco", "agencia", "conta"):
        assert not com(**{**ted, falta: None})
    # A chave PIX de quem escolheu Transferência não conta.
    assert not com(documento="11144477735", forma_pagamento="transferencia", chave_pix="a@b.com")


@pytest.mark.asyncio
async def test_fornecedor_com_pix_e_com_transferencia(client, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    # Opcional no cadastro: sem nada, grava e sai "sem dados de pagamento".
    r = await client.post(FORN, json={"nome": "Sem dados"})
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["forma_pagamento"] is None and f["com_dados_de_pagamento"] is False

    # PIX: fica a Chave; Banco, Agência e Conta mandados junto não são gravados.
    r = await client.post(
        FORN,
        json={
            "nome": "Com PIX",
            "tipo_pessoa": "PJ",
            "documento": CNPJ,
            "forma_pagamento": "pix",
            "chave_pix": "  financeiro@fornecedor.com.br ",
            "banco": "Itaú",
        },
    )
    assert r.status_code == 201, r.text
    pix = r.json()
    assert pix["chave_pix"] == "financeiro@fornecedor.com.br" and pix["banco"] is None
    assert pix["com_dados_de_pagamento"] is True

    # Trocar para Transferência apaga a Chave PIX; sem os três campos, ainda não tem os dados.
    r = await client.patch(f"{FORN}/{pix['id']}", json={"forma_pagamento": "transferencia"})
    assert r.status_code == 200, r.text
    assert r.json()["chave_pix"] is None and r.json()["com_dados_de_pagamento"] is False
    r = await client.patch(
        f"{FORN}/{pix['id']}", json={"banco": "Itaú", "agencia": "0001", "conta": "12345-6"}
    )
    ted = r.json()
    assert (ted["banco"], ted["agencia"], ted["conta"]) == ("Itaú", "0001", "12345-6")
    assert ted["com_dados_de_pagamento"] is True
    # Sem o CPF/CNPJ não tem os dados, mesmo com a Forma completa.
    r = await client.post(
        FORN, json={"nome": "PIX sem documento", "forma_pagamento": "pix", "chave_pix": "x@y.com"}
    )
    assert r.status_code == 201 and r.json()["com_dados_de_pagamento"] is False
    # Forma fora das duas: recusada antes de gravar.
    r = await client.post(FORN, json={"nome": "Boleto", "forma_pagamento": "boleto"})
    assert r.status_code == 422
    # A lista traz os 5 campos e a regra.
    lista = {a["nome"]: a for a in (await client.get(FORN)).json()}
    assert lista["com pix"]["forma_pagamento"] == "transferencia"
    assert lista["sem dados"]["com_dados_de_pagamento"] is False


@pytest.mark.asyncio
async def test_cliente_tambem_tem_dados_de_pagamento(client, make_user, auth_as):
    """M-1099 (18/12/2026): Fornecedor e Cliente viraram o Parceiro: todos aceitam os dados de
    pagamento (até 18/12 o Cliente recusava com `pagamento_so_fornecedor`)."""
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.post(
        CLI,
        json={
            "nome": "Shopee",
            "tipo_pessoa": "PJ",
            "documento": "11222333000181",
            "forma_pagamento": "pix",
            "chave_pix": "x@y.com",
        },
    )
    assert r.status_code == 201, r.text
    cli = r.json()
    assert (cli["forma_pagamento"], cli["com_dados_de_pagamento"]) == ("pix", True)
    r = await client.patch(f"{CLI}/{cli['id']}", json={"chave_pix": "z@y.com"})
    assert r.status_code == 200 and r.json()["chave_pix"] == "z@y.com", r.text
