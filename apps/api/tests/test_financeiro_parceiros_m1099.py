"""M-1099 (Financeiro passo 3, 18/12/2026, prévias 189/190): Fornecedor e Cliente viram o Parceiro.

Cobre o texto do pedido:
1. a migration 0700 (num schema rascunho, carregada do arquivo, marcada "Sistema"): junta os pares
   com o mesmo CPF/CNPJ ou o mesmo nome com CPF/CNPJ igual ou faltando (fica o com dados de
   pagamento; empate: o do papel fornecedor, depois o mais antigo; os vazios vêm do outro);
   reaponta as 5 chaves e o `agente_ids` das tarefas (sem repetir); a tarefa "Só fornecedores" /
   "Só clientes" sem nomes ganha os do papel e toda tarefa vira "todos"; PARA (nada muda) com nome
   igual e CPF/CNPJ diferentes e com chave nova fora da lista; a estrutura fica igual à do model; o
   downgrade recusa;
2. GET /api/financeiro/parceiros: A–Z, A pagar (pagar sem Pago) e A receber (todas), a Empresa do
   grupo; `?ativos=1` só os ativos;
3. permissões: ler = Pagar OU Receber; gravar = só administrador; Chave PIX, Banco, Agência e Conta
   só para o administrador e quem vê a Pagar, nunca a IA do Gerentão; a IA não grava dados de
   banco (gerente_regras, a rota SEM barra final);
4. todos aceitam dados de pagamento; nome e CPF/CNPJ únicos na tabela; papel vazio no novo; as rotas
   antigas respondem igual sem filtrar o papel;
5. a Empresa do grupo: precisa existir; a empresa usada não sai ("É Empresa do grupo de um
   parceiro.");
6. o inativo: some das listas (Reembolso, `?ativos=1`); a conta incluída à mão recusa;
7. o Histórico (nomes) e as chaves do Gerente.

Os testes de cada tela que lia o papel (Contas, Equipe, Tag de envio, lote de Compras, Cotação,
Reembolso, Devolução/Manutenção, tarefas da Contas) foram ajustados nos arquivos delas. Só dados
FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import hashlib
import importlib.util
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import nomes
from app.historico import sql as historico_sql
from app.models import Base, ContaAReceber, Fatura, GerenteAgente, UserRole
from app.models.company import Company
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from app.routers import companies as companies_router
from app.services import erp_acesso, gerente_api, gerente_regras, gerente_rotas
from tests import financeiro_categoria_apoio as cat_apoio

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0700_financeiro_parceiros.py"
ROTA = "/api/financeiro/parceiros"
VER = {"view": True, "edit": False, "delete": False}
TUDO = {"view": True, "edit": True, "delete": True}
CNPJ = "11222333000181"
CPF = "11144477735"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0700_m1099", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _limpar(db: AsyncSession) -> None:
    for modelo in (FinanceiroConta, ContaAReceber, Fatura, FinanceiroAgente, Company):
        await db.execute(delete(modelo))
    await db.execute(delete(FinanceiroCategoria).where(FinanceiroCategoria.nome == "Teste M1099"))
    await db.commit()


@pytest_asyncio.fixture(autouse=True)
async def _limpa(db: AsyncSession):
    await _limpar(db)
    yield
    await db.rollback()
    await _limpar(db)


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


# ============================================================== 1. a migration 0700


def test_0700_na_corrente_e_regras_puras():
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0700_financeiro_parceiros",
        "0699_financeiro_categorias",
    )
    assert mod.REPONTAR == (
        ("financeiro_contas", "agente_id"),
        ("equipes", "fornecedor_id"),
        ("produto_tag_fornecedores", "fornecedor_id"),
        ("import_lotes", "fornecedor_id"),
        ("cotacao_itens", "fornecedor_id"),
    )
    texto = _MIGRATION.read_text(encoding="utf-8")
    assert "SET LOCAL lock_timeout = '5s'" in texto
    # Uma corrente só: depois desta vem só a 0701 (o Parceiro modelo, M-1100).
    apontam = [
        p.name
        for p in _MIGRATION.parent.glob("*.py")
        if '"0700_financeiro_parceiros"' in p.read_text(encoding="utf-8")
        and "down_revision" in p.read_text(encoding="utf-8")
        and p != _MIGRATION
    ]
    assert apontam == ["0701_financeiro_parceiro_modelos.py"]

    def ag(i, nome, doc=None, papel="fornecedor", quando=1, **mais):
        base = dict.fromkeys(mod.COLUNAS)
        base.update(
            id=f"00000000-0000-0000-0000-{i:012d}",
            nome=nome,
            documento=doc,
            papel=papel,
            created_at=datetime(2026, 12, quando, tzinfo=UTC),
        )
        base.update(mais)
        return base

    pix = {"forma_pagamento": "pix", "chave_pix": "pix-falso"}
    # Mesmo nome (sem maiúscula), um sem CPF/CNPJ: juntam; fica o com dados de pagamento.
    a1 = ag(1, "Alfa", CNPJ, "cliente", 5, tipo_pessoa="PJ", **pix)
    a2 = ag(2, "ALFA", None, "fornecedor", 1, email="falso@exemplo.com")
    # Mesmo CPF/CNPJ com nomes diferentes: juntam.
    b1 = ag(3, "Beta", CPF, "fornecedor", 2, tipo_pessoa="PF", telefone="0000")
    b2 = ag(4, "Gama", CPF, "cliente", 3, tipo_pessoa="PF")
    # Empate (ninguém com pagamento): o do papel fornecedor.
    e1 = ag(5, "Zeta", None, "cliente", 1, tipo_pessoa="PJ", inscricao_estadual="123")
    e2 = ag(6, "zeta", None, "fornecedor", 4)
    sozinho = ag(7, "Delta", None, "cliente", 1)
    agentes = [a1, a2, b1, b2, e1, e2, sozinho]
    assert mod.conflitos(agentes) == []
    gs = mod.grupos(agentes)
    assert [[x["id"][-1] for x in g] for g in gs] == [["1", "2"], ["3", "4"], ["6", "5"]]
    # Os vazios do que fica vêm do outro; o CPF/CNPJ vem com o Tipo; a IE só em PJ.
    assert mod.juntado(gs[0])["email"] == "falso@exemplo.com"
    j = mod.juntado(gs[2])
    assert (j["tipo_pessoa"], j["inscricao_estadual"], j["nome"]) == ("PJ", "123", "zeta")
    # Os dados de pagamento vêm em bloco (nunca misturados).
    sem = ag(8, "Omega", None, "fornecedor", 1, forma_pagamento="transferencia", banco="001")
    com = ag(9, "omega", None, "cliente", 2, forma_pagamento="pix", chave_pix="x")
    j = mod.juntado(mod.grupos([sem, com])[0])
    assert (j["forma_pagamento"], j["chave_pix"], j["banco"]) == ("transferencia", None, "001")
    # Nome igual com CPF/CNPJ diferentes: conflito (a migration para e lista).
    outro = ag(10, "alfa", "99888777000166", "fornecedor", 1)
    assert mod.conflitos([a1, outro]) == [(a1["id"], outro["id"])]


async def _catalogo(db: AsyncSession, schema: str, tabela: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f'"{schema}".', "").replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = :t ORDER BY column_name"
            ),
            {"s": schema, "t": tabela},
        )
    ).all()
    constraints = (
        await db.execute(
            text(
                "SELECT co.conname, co.contype::text, pg_get_constraintdef(co.oid) "
                "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = :t ORDER BY co.conname"
            ),
            {"s": schema, "t": tabela},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = :t ORDER BY indexname"
            ),
            {"s": schema, "t": tabela},
        )
    ).all()
    return {
        "colunas": [(r[0], r[1], r[2], limpo(r[3])) for r in colunas],
        "constraints": {r[0]: (r[1], limpo(r[2])) for r in constraints},
        "indices": {r[0]: limpo(r[1]) for r in indices},
    }


# A estrutura de antes da 0700 (a da produção em 18/12/2026, conferida por SELECT só leitura).
REFERENCIAS = (
    ("financeiro_contas", "agente_id", "RESTRICT"),
    ("equipes", "fornecedor_id", "RESTRICT"),
    ("produto_tag_fornecedores", "fornecedor_id", "SET NULL"),
    ("import_lotes", "fornecedor_id", "SET NULL"),
    ("cotacao_itens", "fornecedor_id", "SET NULL"),
)


async def _rascunho_de_antes(db: AsyncSession, modelo: str, r: str) -> None:
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    for comando in historico_sql.funcoes(r):
        await db.execute(text(comando))
    for tabela in (
        "historico_alteracao",
        "historico_evento",
        "companies",
        "financeiro_agentes",
    ):
        await db.execute(
            text(f'CREATE TABLE "{r}".{tabela} (LIKE "{modelo}".{tabela} INCLUDING ALL)')
        )
    ag = f'"{r}".financeiro_agentes'
    # A financeiro_agentes de antes: sem ativo/company_id, papel obrigatório com o CHECK, únicos
    # por papel (os índices do LIKE saem; ficam a chave e os CHECK de hoje, que já existiam).
    for (indice,) in (
        await db.execute(
            text(
                "SELECT indexname FROM pg_indexes WHERE schemaname = :s AND tablename = "
                "'financeiro_agentes' AND indexname NOT LIKE '%pkey'"
            ),
            {"s": r},
        )
    ).all():
        await db.execute(text(f'DROP INDEX "{r}"."{indice}"'))
    for comando in (
        f"ALTER TABLE {ag} DROP COLUMN ativo",
        f"ALTER TABLE {ag} DROP COLUMN company_id",
        f"ALTER TABLE {ag} ALTER COLUMN papel SET NOT NULL",
        f"ALTER TABLE {ag} ADD CONSTRAINT ck_financeiro_agentes_papel_valido "
        "CHECK (papel IN ('fornecedor', 'cliente'))",
        f"CREATE UNIQUE INDEX uq_financeiro_agentes_papel_nome ON {ag} (papel, lower(nome))",
        f"CREATE UNIQUE INDEX uq_financeiro_agentes_papel_documento ON {ag} (papel, documento) "
        "WHERE documento IS NOT NULL",
        f'CREATE TABLE "{r}".pricing_tarefas (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), '
        "agente_tipo text NOT NULL DEFAULT 'todos', agente_ids uuid[] NOT NULL DEFAULT '{}', "
        "CONSTRAINT ck_pricing_tarefas_agente_tipo "
        "CHECK (agente_tipo IN ('todos', 'fornecedor', 'cliente')))",
        historico_sql.criar_gatilho(r, "financeiro_agentes"),
        historico_sql.criar_gatilho(r, "pricing_tarefas"),
    ):
        await db.execute(text(comando))
    for tabela, coluna, regra in REFERENCIAS:
        await db.execute(
            text(
                f'CREATE TABLE "{r}".{tabela} (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), '
                f"{coluna} uuid REFERENCES {ag} (id) ON DELETE {regra})"
            )
        )
        await db.execute(text(historico_sql.criar_gatilho(r, tabela)))
    await db.commit()


def _uid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


async def _semear(db: AsyncSession, r: str) -> None:
    ag = f'"{r}".financeiro_agentes'
    linhas = (
        # (n, papel, nome, tipo, documento, forma, chave, email, telefone, quando)
        (1, "cliente", "Alfa", "PJ", CNPJ, "pix", "pix-falso", None, None, "2026-12-05"),
        (2, "fornecedor", "ALFA", None, None, None, None, "falso@exemplo.com", None, "2026-12-01"),
        (3, "fornecedor", "Beta", "PF", CPF, None, None, None, "0000", "2026-12-02"),
        (4, "cliente", "Gama", "PF", CPF, "pix", "pix-falso-2", None, None, "2026-12-03"),
        (5, "cliente", "Zeta", "PJ", None, None, None, None, None, "2026-12-01"),
        (6, "fornecedor", "zeta", None, None, None, None, None, None, "2026-12-04"),
        (7, "cliente", "Delta", None, None, None, None, None, None, "2026-12-01"),
        (8, "fornecedor", "Epsilon", None, None, None, None, None, None, "2026-12-01"),
    )
    for n, papel, nome, tipo, doc, forma, chave, email, fone, quando in linhas:
        await db.execute(
            text(
                f"INSERT INTO {ag} (id, papel, nome, tipo_pessoa, documento, forma_pagamento, "
                "chave_pix, email, telefone, created_at, updated_at) VALUES (:id, :papel, :nome, "
                ":tipo, :doc, :forma, :chave, :email, :fone, :quando, now())"
            ),
            {
                "id": _uid(n),
                "papel": papel,
                "nome": nome,
                "tipo": tipo,
                "doc": doc,
                "forma": forma,
                "chave": chave,
                "email": email,
                "fone": fone,
                "quando": datetime.fromisoformat(quando).replace(tzinfo=UTC),
            },
        )
    # Quem aponta para as sobras (2 → 1, 3 → 4, 5 → 6) e para quem fica.
    for tabela, coluna, n in (
        ("financeiro_contas", "agente_id", 2),
        ("financeiro_contas", "agente_id", 1),
        ("equipes", "fornecedor_id", 3),
        ("produto_tag_fornecedores", "fornecedor_id", 2),
        ("import_lotes", "fornecedor_id", 5),
        ("cotacao_itens", "fornecedor_id", 3),
    ):
        await db.execute(text(f'INSERT INTO "{r}".{tabela} ({coluna}) VALUES (:a)'), {"a": _uid(n)})
    tarefas = (
        (101, "fornecedor", []),  # sem nomes: ganha os fornecedores de antes
        (102, "cliente", [7]),  # com nome: fica com ele
        (103, "todos", [2, 1, 5]),  # a sobra vira quem fica, sem repetir
        (104, "cliente", []),  # sem nomes: ganha os clientes de antes
    )
    for n, tipo, ids in tarefas:
        await db.execute(
            text(
                f'INSERT INTO "{r}".pricing_tarefas (id, agente_tipo, agente_ids) '
                "VALUES (:id, :tipo, CAST(:ids AS uuid[]))"
            ),
            {"id": _uid(n), "tipo": tipo, "ids": [_uid(i) for i in ids]},
        )
    await db.commit()


async def test_0700_junta_reaponta_marca_sistema_e_fica_igual_ao_model(db: AsyncSession, capsys):
    mod = _carregar()
    modelo = Base.metadata.schema
    r = f"{modelo}_m0700"
    await _rascunho_de_antes(db, modelo, r)
    await _semear(db, r)
    ag = f'"{r}".financeiro_agentes'

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    async def _subir() -> None:
        await (await db.connection()).run_sync(_rodar, "upgrade")

    async def _quantos() -> int:
        return (await db.execute(text(f"SELECT count(*) FROM {ag}"))).scalar_one()

    mod.SCHEMA = r
    try:
        # PARA: nome igual com CPF/CNPJ diferentes (lista os ids); nada muda.
        await db.execute(
            text(
                f"INSERT INTO {ag} (id, papel, nome, tipo_pessoa, documento, created_at, "
                "updated_at) VALUES (:id, 'fornecedor', 'GAMA', 'PJ', '99888777000166', now(), "
                "now())"
            ),
            {"id": _uid(9)},
        )
        await db.commit()
        with pytest.raises(RuntimeError, match="PAROU: 1 par") as erro:
            await _subir()
        assert f"{_uid(4)} × {_uid(9)}" in str(erro.value)
        await db.rollback()
        assert await _quantos() == 9
        await db.execute(text(f"DELETE FROM {ag} WHERE id = :id"), {"id": _uid(9)})
        # PARA: chave nova para o parceiro fora da lista de repontar; nada muda.
        await db.execute(
            text(f'CREATE TABLE "{r}".outra (id uuid PRIMARY KEY, agente_id uuid REFERENCES {ag})')
        )
        await db.commit()
        with pytest.raises(RuntimeError, match="fora da lista de repontar"):
            await _subir()
        await db.rollback()
        await db.execute(text(f'DROP TABLE "{r}".outra'))
        await db.commit()
        assert await _quantos() == 8

        await _subir()
        await db.commit()
        assert "[0700] parceiros: 8 cadastros, 3 grupo(s) juntado(s), 3 sobra(s) apagada(s)" in (
            capsys.readouterr().out
        )

        # Ficam 5: 1 (com pagamento), 4 (com pagamento), 6 (empate: o fornecedor), 7 e 8.
        ficam = {
            str(x[0]): x[1:]
            for x in (
                await db.execute(
                    text(
                        f"SELECT id, nome, papel, tipo_pessoa, documento, email, telefone, "
                        f"forma_pagamento, ativo, company_id FROM {ag}"
                    )
                )
            ).all()
        }
        assert set(ficam) == {_uid(n) for n in (1, 4, 6, 7, 8)}
        # Os vazios vêm da sobra; o papel fica só como informação; todos ativos, sem empresa.
        assert ficam[_uid(1)] == ("Alfa", "cliente", "PJ", CNPJ, "falso@exemplo.com", None,
                                  "pix", True, None)  # fmt: skip
        assert ficam[_uid(4)][4:6] == (None, "0000")
        assert ficam[_uid(6)][:3] == ("zeta", "fornecedor", "PJ")
        # Reapontados.
        for tabela, coluna, esperado in (
            ("financeiro_contas", "agente_id", [1, 1]),
            ("equipes", "fornecedor_id", [4]),
            ("produto_tag_fornecedores", "fornecedor_id", [1]),
            ("import_lotes", "fornecedor_id", [6]),
            ("cotacao_itens", "fornecedor_id", [4]),
        ):
            achados = (
                await db.execute(text(f'SELECT {coluna} FROM "{r}".{tabela} ORDER BY 1'))
            ).scalars()
            assert [str(x) for x in achados] == [_uid(n) for n in esperado], tabela
        # As tarefas: todas "todos"; a sem nomes ganhou os do papel (A–Z, lidos antes, já
        # reapontados); sem repetir.
        tarefas = {
            str(t): (tipo, [str(i) for i in ids])
            for t, tipo, ids in (
                await db.execute(
                    text(f'SELECT id, agente_tipo, agente_ids FROM "{r}".pricing_tarefas')
                )
            ).all()
        }
        assert tarefas == {
            _uid(101): ("todos", [_uid(n) for n in (1, 4, 8, 6)]),
            _uid(102): ("todos", [_uid(7)]),
            _uid(103): ("todos", [_uid(1), _uid(6)]),
            _uid(104): ("todos", [_uid(1), _uid(7), _uid(4), _uid(6)]),
        }
        # O Histórico: as linhas mudadas pelo gatilho e UM evento "Sistema" com elas.
        evento = (
            await db.execute(
                text(
                    f"SELECT req_id, ator_id, ator_nome, via, rota, tela, acao, n_alteracoes, "
                    f'itens_texto FROM "{r}".historico_evento'
                )
            )
        ).one()
        assert evento[1:] == (
            None,
            "Sistema",
            "sistema",
            "/api/financeiro/parceiros",
            "Cadastros › Financeiro › Parceiro",
            "juntou Fornecedor e Cliente no Parceiro (migração 0700)",
            evento[7],
            "3 parceiro(s) juntado(s)",
        )
        alteracoes = (
            await db.execute(
                text(
                    f'SELECT tabela, operacao, count(*) FROM "{r}".historico_alteracao '
                    "WHERE req_id = :req GROUP BY 1, 2 ORDER BY 1, 2"
                ),
                {"req": evento[0]},
            )
        ).all()
        assert evento[7] == sum(a[2] for a in alteracoes) > 0
        por = {(a[0], a[1]): a[2] for a in alteracoes}
        assert por[("financeiro_agentes", "D")] == 3
        assert por[("pricing_tarefas", "U")] >= 4
        assert por[("financeiro_contas", "U")] == 1
        # Depois da migração nada mais vai ao Histórico nesta transação (a marca foi limpa).
        assert (
            await db.execute(text("SELECT current_setting('davinci.ator', true)"))
        ).scalar_one() in (None, "")

        # A estrutura: igual à do model no que a 0700 toca.
        feito = await _catalogo(db, r, "financeiro_agentes")
        do_model = await _catalogo(db, modelo, "financeiro_agentes")
        assert feito["colunas"] == do_model["colunas"]
        assert ("papel", "text", "YES", None) in feito["colunas"]
        checks = {k: v for k, v in feito["constraints"].items() if v[0] == "c"}
        assert checks == {k: v for k, v in do_model["constraints"].items() if v[0] == "c"}
        fk = "fk_financeiro_agentes_company_id_companies"
        assert feito["constraints"][fk] == do_model["constraints"][fk]
        assert "ON DELETE RESTRICT" in feito["constraints"][fk][1]
        for indice in (
            "uq_financeiro_agentes_nome",
            "uq_financeiro_agentes_documento",
            "ix_financeiro_agentes_company_id",
        ):
            assert feito["indices"][indice] == do_model["indices"][indice], indice
        assert not {"uq_financeiro_agentes_papel_nome", "uq_financeiro_agentes_papel_documento"} & (
            set(feito["indices"])
        )
        tarefa = (await _catalogo(db, r, "pricing_tarefas"))["constraints"]
        do_model_t = (await _catalogo(db, modelo, "pricing_tarefas"))["constraints"]
        assert (
            tarefa["ck_pricing_tarefas_agente_tipo"]
            == (do_model_t["ck_pricing_tarefas_agente_tipo"])
        )
        # As regras novas no banco: nome e CPF/CNPJ únicos na tabela (sem o papel); papel vazio.
        for sql, indice in (
            (
                f"INSERT INTO {ag} (id, papel, nome, created_at, updated_at) "
                "VALUES (gen_random_uuid(), 'fornecedor', 'DELTA', now(), now())",
                "uq_financeiro_agentes_nome",
            ),
            (
                f"INSERT INTO {ag} (id, papel, nome, documento, created_at, updated_at) "
                f"VALUES (gen_random_uuid(), 'fornecedor', 'Outro', '{CNPJ}', now(), now())",
                "uq_financeiro_agentes_documento",
            ),
        ):
            with pytest.raises(IntegrityError, match=indice):
                async with db.begin_nested():
                    await db.execute(text(sql))
        await db.execute(
            text(
                f"INSERT INTO {ag} (id, nome, created_at, updated_at) "
                "VALUES (gen_random_uuid(), 'Sem papel', now(), now())"
            )
        )
        await db.commit()

        # O downgrade recusa.
        with pytest.raises(RuntimeError, match=r"\[0700\] não desce"):
            await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.rollback()
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


# ============================================================== 2. a lista


async def _cena(db: AsyncSession) -> dict:
    empresa = Company(razao_social="EMPRESA FALSA LTDA", apelido=f"falsa-{uuid4().hex[:4]}")
    db.add(empresa)
    await db.flush()
    zeca = FinanceiroAgente(
        papel="cliente",
        nome="zeca",
        tipo_pessoa="PJ",
        documento=CNPJ,
        forma_pagamento="pix",
        chave_pix="pix-falso",
        company_id=empresa.id,
    )
    alfa = FinanceiroAgente(
        papel="fornecedor",
        nome="Alfa",
        forma_pagamento="transferencia",
        banco="001",
        agencia="0001",
        conta="1-0",
    )
    beto = FinanceiroAgente(nome="Beto", ativo=False)
    db.add_all([zeca, alfa, beto])
    await db.flush()
    hoje = date(2026, 12, 18)
    db.add_all(
        [
            FinanceiroConta(tipo="pagar", agente_id=alfa.id, vencimento=hoje, valor=Decimal("10")),
            FinanceiroConta(tipo="pagar", agente_id=alfa.id, vencimento=hoje, valor=Decimal("2.5")),
            # Paga: fora do A pagar.
            FinanceiroConta(
                tipo="pagar",
                agente_id=alfa.id,
                vencimento=hoje,
                valor=Decimal("100"),
                pago_em=hoje,
            ),
            # A receber: todas (até o passo 4).
            FinanceiroConta(tipo="receber", agente_id=zeca.id, vencimento=hoje, valor=Decimal("7")),
            # Pagar sem valor: conta, soma zero.
            FinanceiroConta(tipo="pagar", agente_id=zeca.id, vencimento=hoje),
        ]
    )
    await db.commit()
    return {"empresa": empresa, "zeca": zeca, "alfa": alfa, "beto": beto}


async def test_lista_az_com_somas_empresa_e_so_ativos(client, db, make_user, auth_as):
    c = await _cena(db)
    await _admin(make_user, auth_as)
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    lista = r.json()
    assert [x["nome"] for x in lista] == ["Alfa", "Beto", "zeca"]
    por = {x["nome"]: x for x in lista}
    assert (por["Alfa"]["a_pagar"], por["Alfa"]["a_receber"]) == ("12.50", None)
    assert (por["zeca"]["a_pagar"], por["zeca"]["a_receber"]) == ("0", "7.00")
    assert (por["Beto"]["a_pagar"], por["Beto"]["a_receber"]) == (None, None)
    assert (por["zeca"]["company_id"], por["zeca"]["empresa_nome"]) == (
        str(c["empresa"].id),
        c["empresa"].apelido,
    )
    assert (por["Alfa"]["empresa_nome"], por["Beto"]["ativo"], por["Alfa"]["ativo"]) == (
        None,
        False,
        True,
    )
    # O administrador vê os dados de banco.
    assert (por["Alfa"]["banco"], por["zeca"]["chave_pix"]) == ("001", "pix-falso")
    # Os seletores: só os ativos.
    r = await client.get(ROTA, params={"ativos": 1})
    assert [x["nome"] for x in r.json()] == ["Alfa", "zeca"]


async def test_permissoes_ler_pagar_ou_receber_gravar_so_admin_banco_so_pagar(
    client, db, make_user, auth_as
):
    c = await _cena(db)
    # Ler: Pagar OU Receber.
    auth_as(await make_user(permissions={"financeiro_pagar": VER}))
    r = await client.get(ROTA)
    assert r.status_code == 200
    alfa = next(x for x in r.json() if x["nome"] == "Alfa")
    assert (alfa["banco"], alfa["agencia"], alfa["conta"]) == ("001", "0001", "1-0")
    auth_as(await make_user(permissions={"financeiro_receber": TUDO}))
    for rota in (ROTA, "/api/financeiro/agentes/fornecedor", "/api/financeiro/agentes/cliente"):
        r = await client.get(rota)
        assert r.status_code == 200, rota
        por = {x["nome"]: x for x in r.json()}
        # Sem a Pagar: Chave PIX, Banco, Agência e Conta vazios; a Forma e o "com dados" ficam.
        assert (por["Alfa"]["banco"], por["Alfa"]["agencia"], por["Alfa"]["conta"]) == (
            None,
            None,
            None,
        )
        assert (por["zeca"]["chave_pix"], por["zeca"]["forma_pagamento"]) == (None, "pix")
        assert por["zeca"]["com_dados_de_pagamento"] is True
        # As somas e a empresa, sim.
        assert por["Alfa"]["a_pagar"] == "12.50"
    # Sem nenhuma das duas: 403 (cita a Pagar).
    auth_as(await make_user(permissions={"financeiro_contas": TUDO, "empresa": TUDO}))
    r = await client.get(ROTA)
    assert (r.status_code, r.json()["detail"]) == (
        403,
        {"code": "forbidden", "resource": "financeiro_pagar", "action": "view"},
    )
    # Gravar: só o administrador (mesmo com tudo nas duas).
    auth_as(await make_user(permissions={"financeiro_pagar": TUDO, "financeiro_receber": TUDO}))
    for metodo, url, corpo in (
        ("POST", ROTA, {"nome": "Novo"}),
        ("PATCH", f"{ROTA}/{c['alfa'].id}", {"nome": "Outro"}),
        ("DELETE", f"{ROTA}/{c['beto'].id}", None),
        ("POST", f"{ROTA}/excluir-varios", {"ids": [str(c["beto"].id)]}),
    ):
        r = await client.request(metodo, url, json=corpo)
        assert r.status_code == 403, (metodo, url, r.text)
    db.expire_all()
    assert len((await db.scalars(select(FinanceiroAgente))).all()) == 3


async def test_incluir_editar_excluir_pagamento_para_todos_e_repetidos(
    client, db, make_user, auth_as
):
    c = await _cena(db)
    await _admin(make_user, auth_as)
    # Inclui: papel vazio, Ativo marcado, dados de pagamento aceitos, Empresa do grupo.
    r = await client.post(
        ROTA,
        json={
            "nome": "  Parceiro Novo ",
            "tipo_pessoa": "PF",
            "documento": CPF,
            "forma_pagamento": "pix",
            "chave_pix": "pix-falso-3",
            "company_id": str(c["empresa"].id),
        },
    )
    assert r.status_code == 201, r.text
    novo = r.json()
    assert (novo["papel"], novo["ativo"], novo["com_dados_de_pagamento"]) == (None, True, True)
    assert novo["empresa_nome"] == c["empresa"].apelido
    assert (novo["a_pagar"], novo["a_receber"]) == (None, None)
    # Nome e CPF/CNPJ não se repetem na tabela inteira (o papel não separa mais).
    for corpo, codigo in (
        ({"nome": "ZECA"}, "nome_repetido"),
        ({"nome": "Outro", "tipo_pessoa": "PJ", "documento": CNPJ}, "documento_repetido"),
    ):
        for rota in (ROTA, "/api/financeiro/agentes/fornecedor"):
            r = await client.post(rota, json=corpo)
            assert (r.status_code, r.json()["detail"]["code"]) == (409, codigo), (rota, r.text)
    # Empresa que não existe: recusa.
    r = await client.post(ROTA, json={"nome": "X", "company_id": str(uuid4())})
    assert (r.status_code, r.json()["detail"]) == (
        422,
        {"code": "empresa_nao_encontrada", "mensagem": "Empresa não encontrada."},
    )
    # Edita: desativa, tira a empresa; o papel gravado fica.
    r = await client.patch(
        f"{ROTA}/{c['zeca'].id}", json={"ativo": False, "company_id": None, "banco": "237"}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["ativo"], r.json()["company_id"], r.json()["papel"]) == (
        False,
        None,
        "cliente",
    )
    assert (await client.patch(f"{ROTA}/{c['zeca'].id}", json={"ativo": None})).status_code == 422
    # A rota antiga do Cliente edita o "Fornecedor" (não filtra o papel) e o POST dela guarda o
    # papel (só informação).
    r = await client.patch(f"/api/financeiro/agentes/cliente/{c['alfa'].id}", json={"contato": "x"})
    assert r.status_code == 200 and r.json()["papel"] == "fornecedor", r.text
    r = await client.post("/api/financeiro/agentes/cliente", json={"nome": "Pela antiga"})
    assert (r.status_code, r.json()["papel"]) == (201, "cliente")
    # Excluir: em uso não sai; sem uso sai; a lixeira confere e exclui.
    r = await client.delete(f"{ROTA}/{c['alfa'].id}")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "em_uso"
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [novo["id"]], "so_conferir": True})
    assert r.status_code == 200, r.text
    assert (await client.delete(f"{ROTA}/{novo['id']}")).status_code == 204
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [str(c["beto"].id)]})
    assert r.status_code == 200 and r.json()["excluidos"] == [str(c["beto"].id)], r.text
    assert (await client.delete(f"{ROTA}/{uuid4()}")).status_code == 404


async def test_empresa_do_grupo_usada_nao_sai(db):
    c = await _cena(db)
    with pytest.raises(IntegrityError) as erro:
        async with db.begin_nested():
            await db.delete(c["empresa"])
            await db.flush()
    assert companies_router._motivo_presa(erro.value) == "É Empresa do grupo de um parceiro."
    await db.rollback()


# ============================================================== 3. o inativo nas listas


async def test_inativo_some_das_listas_e_a_conta_a_mao_recusa(
    client, db, make_user, auth_as, monkeypatch
):
    c = await _cena(db)
    # A lista do Reembolso é de quem abre o Pedidos inteiro (o ERP liberado).
    u = await make_user(role=UserRole.ADMIN, email="parceiro-m1099@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    r = await client.get("/api/pedidos-venda/reembolsos/fornecedores")
    assert r.status_code == 200, r.text
    nomes_ = [x["nome"] for x in r.json()["fornecedores"]]
    assert "Beto" not in nomes_ and {"Alfa", "zeca"} <= set(nomes_)
    # A conta incluída à mão: o inativo não; o ativo (de qualquer papel) sim. M-1102: com Empresa e
    # Categoria; M-1120: e com o Centro de custo (a Pagar pede).
    from app.models.centro_custo import CentroCusto

    categoria = FinanceiroCategoria(
        nome="Teste M1099", tipo_id=await cat_apoio.tipo_id(db, "fora_resultado")
    )
    centro = CentroCusto(nome=f"Centro M1099 {uuid4().hex[:4]}")
    db.add_all([categoria, centro])
    await db.commit()
    corpo = {
        "vencimento": "2027-01-01",
        "valor": "1",
        "company_id": str(c["empresa"].id),
        "categoria_id": str(categoria.id),
        "centro_custo_id": str(centro.id),
    }
    r = await client.post(
        "/api/financeiro/contas/pagar", json={**corpo, "agente_id": str(c["beto"].id)}
    )
    assert (r.status_code, r.json()["detail"]["mensagem"]) == (
        422,
        "Escolha um parceiro de Cadastros › Financeiro › Parceiro.",
    )
    for tipo in ("pagar", "receber"):
        r = await client.post(
            f"/api/financeiro/contas/{tipo}", json={**corpo, "agente_id": str(c["zeca"].id)}
        )
        assert r.status_code == 201, r.text


# ============================================================== 4. a IA do Gerentão

SENHA = "p" * 64


@pytest.fixture
def redis_falso(monkeypatch):
    import app.redis_client as rc

    class _Falso:
        def __init__(self):
            self.usados: set[str] = set()

        async def set(self, chave, _valor, ex=None, nx=False):
            if chave in self.usados:
                return None
            self.usados.add(chave)
            return True

    monkeypatch.setattr(rc, "redis", _Falso())


@pytest_asyncio.fixture
async def gerentao(db, redis_falso):
    g = GerenteAgente(
        id=uuid4(),
        nome="Gerentão",
        areas=["vendas"],
        token_hash=hashlib.sha256(SENHA.encode()).hexdigest(),
        api_toda=True,
        last_used_at=datetime.now(UTC),
    )
    u = gerente_api.usuario_do_gerente(g)
    db.add(u)
    await db.flush()
    g.user_id = u.id
    db.add(g)
    await db.commit()
    return g


async def test_ia_le_sem_dados_de_banco_e_nao_grava_banco(client, db, gerentao):
    c = await _cena(db)
    h = {"X-Gerente-Token": SENHA}
    r = await client.get(ROTA, headers=h)
    assert r.status_code == 200, r.text
    por = {x["nome"]: x for x in r.json()}
    assert (por["Alfa"]["banco"], por["Alfa"]["conta"], por["zeca"]["chave_pix"]) == (
        None,
        None,
        None,
    )
    # Dados de banco: nem no incluir (a raiz, sem barra) nem no editar.
    for metodo, url, corpo in (
        ("POST", ROTA, {"nome": "Pela IA", "chave_pix": "x"}),
        ("POST", ROTA, {"nome": "Pela IA", "agencia": "1"}),
        ("PATCH", f"{ROTA}/{c['alfa'].id}", {"forma_pagamento": "pix"}),
    ):
        r = await client.request(metodo, url, headers=h, json=corpo)
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "campo_so_do_eduardo"), (
            metodo,
            corpo,
            r.text,
        )
    for campo in ("banco", "agencia", "conta", "chave_pix", "forma_pagamento"):
        assert gerente_regras.campo_so_dele("POST", ROTA, {campo: "x"}), campo
        assert gerente_regras.campo_so_dele("PATCH", f"{ROTA}/{uuid4()}", {campo: "x"}), campo
    assert gerente_regras.campo_so_dele("POST", ROTA, {"nome": "x", "ativo": False}) is None
    # Sem dado de banco: pede o aviso (cuidado "financeiro") antes de gravar.
    r = await client.post(ROTA, headers=h, json={"nome": "Pela IA"})
    assert r.status_code == 428, r.text
    assert r.json()["detail"]["acao"] == f"POST {ROTA}"


def test_chaves_do_gerente_e_nomes_do_historico():
    for rota, tipo in (
        ("POST /api/financeiro/parceiros", "financeiro"),
        ("PATCH /api/financeiro/parceiros/{id_}", "financeiro"),
        ("DELETE /api/financeiro/parceiros/{id_}", "apaga"),
        ("POST /api/financeiro/parceiros/excluir-varios", "apaga"),
    ):
        assert gerente_rotas.CUIDADOS[rota][0] == tipo, rota
    # As antigas ficam.
    assert any(k.startswith("POST /api/financeiro/agentes/") for k in gerente_rotas.CUIDADOS)
    assert nomes.nome_tabela("financeiro_agentes") == "Parceiro (Cadastros › Financeiro)"
    assert nomes.nome_campo("company_id", "financeiro_agentes") == "Empresa do grupo"
    assert nomes.nome_campo("ativo", "financeiro_agentes") == "Ativo"
    assert nomes.tela_da_api(ROTA) == "Cadastros › Financeiro › Parceiro"
    assert nomes.tela_da_api(f"{ROTA}/{uuid4()}") == "Cadastros › Financeiro › Parceiro"
    assert nomes.tela_da_pagina("/cadastros/financeiro-parceiro") == (
        "Cadastros › Financeiro › Parceiro"
    )
    # Os nomes antigos ficam (registros de antes).
    assert nomes.tela_da_api("/api/financeiro/agentes/cliente") == (
        "Cadastros › Financeiro › Cliente"
    )
