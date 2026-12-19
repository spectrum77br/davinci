"""M-1093 (Financeiro fase 2, prévia 188 aprovada pelo dono em 17/12/2026): Cadastros › Financeiro ›
Categoria, a categoria financeira.

Cobre o texto do pedido:
1. a tabela `financeiro_categorias` (migration 0699, num schema rascunho, carregada do arquivo):
   igual ao model, com o gatilho do Histórico, nasce VAZIA, nome único no mesmo grupo (sem
   diferenciar maiúscula; "Frete" sem grupo e "FRETE" dentro de Transporte podem), tipo só dos
   três, grupo nunca ela mesma, FK RESTRICT, bling_id único; o downgrade recusa com categoria e,
   vazia, desce;
2. a carga única (simula antes; `--gravar` grava): as 64 do Bling com o MESMO nome e o MESMO pai e
   o bling_id, "Vendas em marketplace" (receita, sem grupo), 12 'fora_resultado' e 52 'despesa';
   rodar de novo não repete; a que a tela já tem fica (aviso); bling_categories.py intocado;
3. as rotas: listar, incluir, editar, excluir (e a lixeira); grupo só categoria sem grupo (um
   nível); excluir só sem uso (o grupo com categorias dentro é recusado com o motivo; desativar
   pode);
4. a permissão dos outros cadastros de Cadastros › Financeiro (só administrador); o Histórico por
   ação; a IA do Gerente lê e inclui com aviso, mas não altera nem exclui (BLOQUEADAS);
5. desde a M-1101 (fase 3), a categoria entra na conta a pagar/receber (em uso: só desativar).

M-1115 (19/12/2026): o Grupo e o Tipo viraram cadastros (migration 0711). Aqui ficam as regras de
antes que continuam (pela tela de antes, que manda `parent_id` e `tipo`); o grupo deixou de ser uma
categoria (não há mais "um nível só" nem "o grupo com categorias dentro não sai"). O novo está em
test_financeiro_categoria_cadastros_m1115.py.

A tabela nova não está no `_wipe` do conftest (arquivo de outros): a fixture daqui limpa. Só dados
FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import hashlib
import importlib.util
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erp_local import bling_categories
from app.historico import nomes
from app.historico import sql as historico_sql
from app.models import Base, GerenteAgente, HistoricoAlteracao, HistoricoEvento, UserRole
from app.models.financeiro_contas import (
    TIPO_ANTIGO,
    FinanceiroCategoria,
    FinanceiroCategoriaGrupo,
    FinanceiroCategoriaTipo,
    FinanceiroConta,
)
from app.security.jwt import issue_session_token
from app.services import financeiro_categorias_carga as carga_mod
from app.services import gerente_api, gerente_regras, gerente_rotas
from tests import financeiro_categoria_apoio as cat_apoio

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0699_financeiro_categorias.py"
ROTA = "/api/financeiro/categorias"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0699_m1093", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _limpar(db: AsyncSession) -> None:
    # M-1115: as categorias e os grupos (os tipos da carga ficam: os outros testes usam).
    await db.execute(delete(FinanceiroCategoria))
    await db.execute(delete(FinanceiroCategoriaGrupo))
    await db.commit()


@pytest_asyncio.fixture(autouse=True)
async def _limpa(db: AsyncSession):
    await _limpar(db)
    # M-1115: os três tipos da carga (a tela de antes manda 'despesa'… e o servidor acha o tipo).
    for antigo in ("despesa", "fora_resultado", "receita"):
        await cat_apoio.tipo_id(db, antigo)
    await db.commit()
    yield
    await db.rollback()
    await _limpar(db)


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _incluir(client, nome, tipo="despesa", **mais):
    r = await client.post(ROTA, json={"nome": nome, "tipo": tipo, **mais})
    assert r.status_code == 201, r.text
    return r.json()


# ============================================================== 1. migration 0699


def test_0699_na_corrente_e_so_cria():
    mod = _carregar()
    assert mod.revision == "0699_financeiro_categorias"
    assert mod.down_revision == "0688_nf_faturamento_recado"
    assert mod.TABELA == "financeiro_categorias"
    fonte = _MIGRATION.read_text(encoding="utf-8")
    codigo = fonte.split('"""', 2)[2]  # sem o docstring
    codigo = "\n".join(linha.split("#")[0] for linha in codigo.splitlines())
    subida = codigo.split("def downgrade")[0]
    # Nada de mudar dado nem tabela de hoje: só cria a tabela nova (vazia).
    assert not re.search(
        r"\bUPDATE\s+\S+\s+SET\b|\bDELETE\s+FROM\b|\bINSERT\s+INTO\b|bulk_insert|\bDROP\b"
        r"|op\.(alter_column|drop_column|drop_table|add_column)",
        subida,
    )
    assert "SET LOCAL lock_timeout = '5s'" in subida
    assert subida.count("CREATE TRIGGER historico_captura") == 1
    # Uma corrente só: depois desta vem só a 0700 do Parceiro (M-1099, 18/12/2026).
    versoes = _MIGRATION.parent
    apontam = [
        p.name
        for p in versoes.glob("*.py")
        if '"0699_financeiro_categorias"' in p.read_text(encoding="utf-8")
        and "down_revision" in p.read_text(encoding="utf-8")
        and p != _MIGRATION
    ]
    assert apontam == ["0700_financeiro_parceiros.py"]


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
        "constraints": [(r[0], r[1], limpo(r[2])) for r in constraints],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


async def test_0699_igual_ao_model_vazia_regras_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0699"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for comando in historico_sql.funcoes(rascunho):
        await db.execute(text(comando))
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    t = f'"{rascunho}".financeiro_categorias'
    mod.SCHEMA = rascunho
    try:
        await (await db.connection()).run_sync(_rodar, "upgrade")
        await db.commit()
        feito = await _catalogo(db, rascunho, "financeiro_categorias")
        assert feito["colunas"], "a migration não criou a tabela"
        # M-1115: a 0711 mudou a tabela depois (grupo_id, tipo_id); a 0699 + a 0711 = o model está
        # em test_financeiro_categoria_cadastros_m1115.py.
        assert [c[0] for c in feito["colunas"]] == [
            "ativa",
            "bling_id",
            "created_at",
            "id",
            "nome",
            "parent_id",
            "tipo",
            "updated_at",
        ]
        fk = {c[0]: c[2] for c in feito["constraints"]}
        assert fk["fk_financeiro_categorias_parent_id_financeiro_categorias"] == (
            "FOREIGN KEY (parent_id) REFERENCES financeiro_categorias(id) ON DELETE RESTRICT"
        )
        gatilho = (
            await db.execute(
                text(
                    "SELECT count(*) FROM pg_trigger WHERE tgname = 'historico_captura' "
                    f"AND tgrelid = '{t}'::regclass"
                )
            )
        ).scalar_one()
        assert gatilho == 1
        # Nasce vazia.
        assert (await db.execute(text(f"SELECT count(*) FROM {t}"))).scalar_one() == 0

        # As regras do banco: ativa padrão sim; nome único no mesmo grupo sem diferenciar
        # maiúscula; "Frete" sem grupo e "FRETE" dentro de outro podem.
        await db.execute(
            text(
                f"INSERT INTO {t} (id, nome, tipo, bling_id) VALUES "
                "('00000000-0000-0000-0000-0000000000a1', 'Transporte', 'despesa', '1'), "
                "('00000000-0000-0000-0000-0000000000a2', 'Frete', 'despesa', NULL)"
            )
        )
        await db.execute(
            text(
                f"INSERT INTO {t} (nome, tipo, parent_id) VALUES "
                "('FRETE', 'despesa', '00000000-0000-0000-0000-0000000000a1')"
            )
        )
        ativas = (await db.execute(text(f"SELECT bool_and(ativa) FROM {t}"))).scalar_one()
        assert ativas is True
        await db.commit()
        grupo = "'00000000-0000-0000-0000-0000000000a1'"
        for sql in (
            f"INSERT INTO {t} (nome, tipo) VALUES ('frete', 'despesa')",  # mesmo nome, sem grupo
            f"INSERT INTO {t} (nome, tipo, parent_id) VALUES ('Frete', 'despesa', {grupo})",
            f"INSERT INTO {t} (nome, tipo) VALUES ('X', 'outro')",  # tipo fora dos três
            f"INSERT INTO {t} (nome, tipo) VALUES ('  ', 'despesa')",  # nome vazio
            f"INSERT INTO {t} (nome, tipo) VALUES ('{'x' * 101}', 'despesa')",  # comprido
            f"INSERT INTO {t} (nome) VALUES ('Sem tipo')",  # tipo obrigatório
            f"INSERT INTO {t} (nome, tipo, bling_id) VALUES ('Outro', 'receita', '1')",  # bling_id
            f"UPDATE {t} SET parent_id = id WHERE nome = 'Transporte'",  # ela mesma
            f"DELETE FROM {t} WHERE nome = 'Transporte'",  # o grupo com categoria dentro
        ):
            with pytest.raises(Exception):  # noqa: B017, PT011
                async with db.begin_nested():
                    await db.execute(text(sql))
        await db.commit()

        # Com categoria cadastrada, o downgrade recusa e nada muda.
        with pytest.raises(RuntimeError, match="apagaria dado"):
            await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.rollback()
        assert (await db.execute(text(f"SELECT count(*) FROM {t}"))).scalar_one() == 3
        await db.execute(text(f"DELETE FROM {t} WHERE parent_id IS NOT NULL"))
        await db.execute(text(f"DELETE FROM {t}"))
        await db.commit()

        # Vazia, desce (a tabela some) e sobe de novo igual.
        await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.commit()
        existe = (await db.execute(text("SELECT to_regclass(:t)"), {"t": t})).scalar_one()
        assert existe is None
        await (await db.connection()).run_sync(_rodar, "upgrade")
        await db.commit()
        assert await _catalogo(db, rascunho, "financeiro_categorias") == feito
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ============================================================== 2. a carga única

FORA = {
    "Compras",
    "BRAS",
    "IMPORTADO",
    "USADOS",
    "Y",
    "Consórcio",
    "Financiamento",
    "Importação",
    "Investimento",
    "Loteamento",
    "IMOBILIZADO (ATIVO)",
    "Retirada",
}


async def _todas(db: AsyncSession) -> list[FinanceiroCategoria]:
    db.expire_all()
    return list((await db.scalars(select(FinanceiroCategoria))).all())


async def _grupos(db: AsyncSession) -> dict:
    """M-1115: {grupo_id: nome} (o grupo é cadastro)."""
    return {g.id: g.nome for g in (await db.scalars(select(FinanceiroCategoriaGrupo))).all()}


async def _antigos(db: AsyncSession) -> dict:
    """M-1115: {tipo_id: o tipo da lista fixa de antes, pelo "Aparece em"}."""
    return {
        t.id: TIPO_ANTIGO[t.aparece_em]
        for t in (await db.scalars(select(FinanceiroCategoriaTipo))).all()
    }


def test_carga_os_doze_fora_do_resultado_pelo_nome():
    # Os códigos da carga são, um a um, os nomes do texto do pedido (e existem na lista do Bling).
    assert len(bling_categories.CATEGORIES) == 64
    assert (
        {bling_categories.CATEGORIES[b][0] for b in carga_mod.FORA_DO_RESULTADO}
        == FORA
        == set(carga_mod.FORA_DO_RESULTADO.values())
    )
    # Compras e as filhas BRAS, IMPORTADO, USADOS e Y; IMOBILIZADO (ATIVO) dentro de Material.
    pai = {
        n: bling_categories.CATEGORIES.get(p, ("—",))[0]
        for n, p in bling_categories.CATEGORIES.values()
    }
    assert {n for n, g in pai.items() if g == "Compras"} == {"BRAS", "IMPORTADO", "USADOS", "Y"}
    assert pai["IMOBILIZADO (ATIVO)"] == "Material"


async def test_carga_simula_grava_e_nao_repete(db: AsyncSession):
    fonte_antes = Path(bling_categories.__file__).read_bytes()

    # Simulação: nada gravado, o relatório diz o que vai entrar.
    r = await carga_mod.carga(db, gravar=False)
    assert not r.gravado
    assert await _todas(db) == []
    assert len(r.novas) == 65 and r.ja_tinham == 0 and r.avisos == []
    assert r.por_tipo() == {"despesa": 52, "fora_resultado": 12, "receita": 1}
    linhas = r.linhas()
    assert linhas[0] == "SIMULAÇÃO: nada gravado (--gravar para gravar)"
    assert "DESPESA · 52 CATEGORIAS" in linhas
    assert "FORA DO RESULTADO · 12 CATEGORIAS" in linhas
    assert "RECEITA · 1 CATEGORIA" in linhas
    # A categoria com filhas e, logo abaixo, as filhas em A–Z.
    i = linhas.index("   - Contas Consumo [14693939024]")
    assert linhas[i + 1 : i + 5] == [
        "      - ÁGUA (em Contas Consumo) [14708970636]",
        "      - ENERGIA (em Contas Consumo) [14708970637]",
        "      - INTERNET (em Contas Consumo) [14708970704]",
        "      - TELEFONE (em Contas Consumo) [14708970767]",
    ]
    assert "   - Vendas em marketplace [nova]" in linhas

    # Gravar: as 65, com o MESMO nome, o MESMO pai (desde a M-1115, o grupo com o nome dele) e o
    # bling_id; ativas.
    r = await carga_mod.carga(db, gravar=True)
    assert r.gravado and len(r.novas) == 65
    todas = await _todas(db)
    assert len(todas) == 65
    grupo_de = await _grupos(db)
    antigo = await _antigos(db)
    por_bling = {c.bling_id: c for c in todas if c.bling_id}
    assert set(por_bling) == set(bling_categories.CATEGORIES)
    for bling_id, (nome, pai) in bling_categories.CATEGORIES.items():
        c = por_bling[bling_id]
        assert c.nome == nome
        if pai is None:
            assert c.grupo_id is None, nome
        else:
            assert grupo_de[c.grupo_id] == bling_categories.CATEGORIES[pai][0], nome
        assert antigo[c.tipo_id] == ("fora_resultado" if nome in FORA else "despesa"), nome
        assert c.ativa is True
    # Os 7 grupos (as categorias do Bling com categorias dentro) e os 3 tipos da carga.
    assert sorted(grupo_de.values()) == [
        "Compras",
        "Contas Consumo",
        "Folha",
        "Material",
        "Reembolso Cliente",
        "Taxa",
        "Transporte",
    ]
    nova = [c for c in todas if not c.bling_id]
    assert [(c.nome, antigo[c.tipo_id], c.grupo_id, c.ativa) for c in nova] == [
        ("Vendas em marketplace", "receita", None, True)
    ]
    assert await carga_mod.contagem(db) == {"despesa": 52, "fora_resultado": 12, "receita": 1}
    # Ficam como estão: "Frete" sem grupo, "FRETE" dentro de Transporte, "Y" dentro de Compras.
    grupos = {(c.nome, grupo_de.get(c.grupo_id)) for c in todas}
    assert {("Frete", None), ("FRETE", "Transporte"), ("Y", "Compras")} <= grupos

    # De novo: nada repete.
    r = await carga_mod.carga(db, gravar=True)
    assert r.novas == [] and r.ja_tinham == 65 and r.avisos == []
    assert r.linhas()[:2] == ["GRAVADO", "Categorias novas: 0 (já estavam: 65)"]
    assert len(await _todas(db)) == 65
    # bling_categories.py não é tocado.
    assert Path(bling_categories.__file__).read_bytes() == fonte_antes


async def test_carga_respeita_o_que_a_tela_ja_tem(db: AsyncSession):
    # O dono já cadastrou "folha" (sem grupo) e "Vendas em marketplace" pela tela.
    folha = FinanceiroCategoria(nome="folha", tipo_id=await cat_apoio.tipo_id(db, "despesa"))
    receita = await cat_apoio.tipo_id(db, "receita")
    db.add_all([folha, FinanceiroCategoria(nome="Vendas em marketplace", tipo_id=receita)])
    await db.commit()
    r = await carga_mod.carga(db, gravar=True)
    assert len(r.novas) == 63
    assert r.avisos == ['"Folha" sem grupo já existe (cadastrada na tela): não mexida']
    assert r.ja_tinham == 1  # a "Vendas em marketplace" da tela fica como está
    todas = await _todas(db)
    assert len(todas) == 65
    # As de dentro de Folha entram no grupo com o nome da que já estava, que fica como era (sem
    # código).
    grupo_de = await _grupos(db)
    dentro = sorted(c.nome for c in todas if grupo_de.get(c.grupo_id) == "folha")
    assert dentro == ["ACORDO", "ENVIOS", "PGTO"]
    await db.refresh(folha)
    assert (folha.nome, folha.bling_id) == ("folha", None)


# ============================================================== 3. as rotas


async def test_incluir_listar_grupo_e_repetido(client, make_user, auth_as):
    # Pela tela de antes (M-1115: ela manda `parent_id` e `tipo`; o servidor traduz).
    await _admin(make_user, auth_as)
    assert (await client.get(ROTA)).json() == []

    transporte = await _incluir(client, "  Transporte ")
    assert (transporte["nome"], transporte["parent_id"], transporte["grupo"]) == (
        "Transporte",
        None,
        None,
    )
    assert (transporte["tipo"], transporte["ativa"], transporte["bling_id"]) == (
        "despesa",
        True,
        None,
    )
    assert (transporte["tipo_nome"], transporte["aparece_em"], transporte["efeito"]) == (
        "Despesa",
        "pagar",
        "diminui",
    )
    # Escolher a categoria Transporte como grupo = o grupo Transporte (criado agora); a saída
    # continua dizendo a categoria (`parent_id`) para a tela de antes.
    frete_dentro = await _incluir(client, "FRETE", parent_id=transporte["id"])
    assert (frete_dentro["grupo"], frete_dentro["parent_id"]) == ("Transporte", transporte["id"])
    assert frete_dentro["grupo_id"] and frete_dentro["grupo_id"] != transporte["id"]
    # "Frete" sem grupo pode (outro grupo); "frete" de novo sem grupo, não.
    await _incluir(client, "Frete", parent_id="")
    await _incluir(client, "Vendas em marketplace", "receita", ativa=False)
    await _incluir(client, "Retirada", "fora_resultado")
    for corpo in (
        {"nome": "frete", "tipo": "despesa"},
        {"nome": " Frete ", "tipo": "receita"},
        {"nome": "frete", "tipo": "despesa", "parent_id": transporte["id"]},
        {"nome": "frete", "tipo": "despesa", "grupo_id": frete_dentro["grupo_id"]},
    ):
        r = await client.post(ROTA, json=corpo)
        assert r.status_code == 409, corpo
        assert r.json()["detail"] == {
            "code": "categoria_repetida",
            "mensagem": "Já existe uma categoria com este nome neste grupo.",
        }

    lista = (await client.get(ROTA)).json()
    assert [(c["nome"], c["grupo"], c["tipo"], c["ativa"], c["filhas"]) for c in lista] == [
        ("Frete", None, "despesa", True, 0),
        ("FRETE", "Transporte", "despesa", True, 0),
        ("Retirada", None, "fora_resultado", True, 0),
        ("Transporte", None, "despesa", True, 1),
        ("Vendas em marketplace", None, "receita", False, 0),
    ]
    assert [c["tipo_nome"] for c in lista] == [
        "Despesa",
        "Despesa",
        "Fora do resultado",
        "Despesa",
        "Receita",
    ]

    # Grupo que não existe; tipo, nome, campo a mais e o de antes junto com o novo.
    r = await client.post(ROTA, json={"nome": "X", "tipo": "despesa", "parent_id": str(uuid4())})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "grupo_nao_encontrado"
    for corpo in (
        {"nome": "X", "tipo": "outro"},
        {"nome": "X"},
        {"nome": "   ", "tipo": "despesa"},
        {"nome": "x" * 101, "tipo": "despesa"},
        {"nome": "X", "tipo": "despesa", "bling_id": "123"},  # o código do Bling não se grava
        {"tipo": "despesa"},
        {"nome": "X", "tipo": "despesa", "tipo_id": transporte["tipo_id"]},
        {
            "nome": "X",
            "tipo": "despesa",
            "parent_id": transporte["id"],
            "grupo_id": frete_dentro["grupo_id"],
        },
    ):
        assert (await client.post(ROTA, json=corpo)).status_code == 422, corpo
    assert (await client.post(ROTA, json={"nome": "y" * 100, "tipo": "despesa"})).status_code == 201


async def test_editar(client, make_user, auth_as):
    await _admin(make_user, auth_as)
    contas = await _incluir(client, "Contas Consumo")
    agua = await _incluir(client, "ÁGUA", parent_id=contas["id"])
    material = await _incluir(client, "Material")
    solta = await _incluir(client, "Energia")

    # Só o que veio muda.
    r = await client.patch(f"{ROTA}/{solta['id']}", json={"nome": "ENERGIA"})
    assert r.status_code == 200 and (r.json()["nome"], r.json()["tipo"]) == ("ENERGIA", "despesa")
    r = await client.patch(f"{ROTA}/{solta['id']}", json={"parent_id": contas["id"]})
    assert r.status_code == 200 and r.json()["grupo"] == "Contas Consumo"
    assert r.json()["grupo_id"] == agua["grupo_id"]  # o mesmo grupo, não outro
    r = await client.patch(f"{ROTA}/{solta['id']}", json={"tipo": "fora_resultado", "ativa": False})
    assert (r.json()["tipo"], r.json()["tipo_nome"], r.json()["ativa"], r.json()["nome"]) == (
        "fora_resultado",
        "Fora do resultado",
        False,
        "ENERGIA",
    )
    # Tirar do grupo: null ou "".
    r = await client.patch(f"{ROTA}/{solta['id']}", json={"parent_id": None})
    assert r.status_code == 200 and (r.json()["parent_id"], r.json()["grupo"]) == (None, None)
    r = await client.patch(f"{ROTA}/{agua['id']}", json={"parent_id": ""})
    assert r.status_code == 200 and r.json()["grupo"] is None
    await client.patch(f"{ROTA}/{agua['id']}", json={"parent_id": contas["id"]})

    # Nome, Tipo e Ativa não ficam vazios; campo a mais e o código do Bling, não.
    for corpo in (
        {"nome": None},
        {"tipo": None},
        {"tipo_id": None},
        {"ativa": None},
        {"nome": " "},
        {"bling_id": "1"},
    ):
        r = await client.patch(f"{ROTA}/{solta['id']}", json=corpo)
        assert r.status_code == 422, corpo
    # Ela mesma, não.
    r = await client.patch(f"{ROTA}/{material['id']}", json={"parent_id": material["id"]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "grupo_ela_mesma"
    # Repetido no grupo de destino (renomear ou mudar de grupo).
    await _incluir(client, "Água", parent_id=material["id"])
    r = await client.patch(f"{ROTA}/{agua['id']}", json={"parent_id": material["id"]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "categoria_repetida"
    r = await client.patch(f"{ROTA}/{solta['id']}", json={"nome": "material"})
    assert r.status_code == 409
    # A caixa do próprio nome pode mudar.
    r = await client.patch(f"{ROTA}/{material['id']}", json={"nome": "MATERIAL"})
    assert r.status_code == 200 and r.json()["nome"] == "MATERIAL"
    assert (await client.patch(f"{ROTA}/{uuid4()}", json={"nome": "Z"})).status_code == 404
    # M-1115: o grupo é cadastro, sem "um nível só": a categoria Contas Consumo (com o grupo do
    # mesmo nome) pode entrar no grupo Material (criado com o nome que a categoria tinha; renomear a
    # categoria não renomeia o grupo).
    r = await client.patch(f"{ROTA}/{contas['id']}", json={"parent_id": material["id"]})
    assert r.status_code == 200 and r.json()["grupo"] == "Material", r.text


async def test_corrida_no_nome_repetido_vira_409(client, make_user, auth_as, monkeypatch):
    """Dois salvamentos ao mesmo tempo com o mesmo nome: a conferência passa nos dois e o índice
    único barra o segundo; a resposta é a mesma recusa, não erro 500."""
    from app.services import financeiro_categorias as regras

    await _admin(make_user, auth_as)
    await _incluir(client, "Aluguel")

    async def _nunca(*_a, **_k):
        return False

    monkeypatch.setattr(regras, "ja_existe", _nunca)
    r = await client.post(ROTA, json={"nome": "ALUGUEL", "tipo": "despesa"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "categoria_repetida"


async def test_excluir_um_e_a_lixeira(client, make_user, auth_as):
    await _admin(make_user, auth_as)
    folha = await _incluir(client, "Folha")
    pgto = await _incluir(client, "PGTO", parent_id=folha["id"])
    acordo = await _incluir(client, "ACORDO", parent_id=folha["id"])
    livre = await _incluir(client, "Doação")
    outro = await _incluir(client, "Juros")

    # Desativar pode.
    r = await client.patch(f"{ROTA}/{folha['id']}", json={"ativa": False})
    assert r.status_code == 200 and r.json()["ativa"] is False
    # Sem uso, sai de vez.
    assert (await client.delete(f"{ROTA}/{livre['id']}")).status_code == 204
    assert (await client.delete(f"{ROTA}/{livre['id']}")).status_code == 404

    # A janela da lixeira mostra antes o uso de cada uma (só confere: nada sai). M-1115: a categoria
    # Folha não segura mais as de dentro (elas estão no GRUPO Folha, que é outro cadastro).
    r = await client.post(
        f"{ROTA}/excluir-varios", json={"ids": [folha["id"], outro["id"]], "so_conferir": True}
    )
    assert r.status_code == 200, r.text
    assert r.json()["detalhes"] == {folha["id"]: "sem uso", outro["id"]: "sem uso"}
    assert len((await client.get(ROTA)).json()) == 4

    # A categoria Folha sai sozinha; as de dentro ficam no grupo Folha.
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [folha["id"], outro["id"]]})
    assert sorted(r.json()["excluidos"]) == sorted([folha["id"], outro["id"]])
    assert r.json()["recusados"] == []
    restam = (await client.get(ROTA)).json()
    assert [(c["nome"], c["grupo"], c["parent_id"]) for c in restam] == [
        ("ACORDO", "Folha", None),
        ("PGTO", "Folha", None),
    ]
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [pgto["id"], acordo["id"]]})
    assert sorted(r.json()["excluidos"]) == sorted([pgto["id"], acordo["id"]])
    assert (await client.get(ROTA)).json() == []
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [str(uuid4()), "x"]})
    assert r.json()["excluidos"] == [] and len(r.json()["recusados"]) == 2


async def test_a_categoria_entra_na_conta_na_fase_3():
    # M-1101 (fase 3, migration 0702): a conta a pagar/receber ganhou a categoria (RESTRICT). O
    # excluir da categoria usada numa conta está em test_financeiro_contas_m1101.py.
    assert [c.name for c in FinanceiroConta.__table__.c if "categoria" in c.name] == [
        "categoria_id"
    ]
    (fk,) = FinanceiroConta.__table__.c.categoria_id.foreign_keys
    assert (fk.column.table.name, fk.ondelete) == ("financeiro_categorias", "RESTRICT")


# ============================================================== 4. permissão, Histórico e Gerente


async def test_so_administrador(client, make_user, auth_as):
    tudo = {"view": True, "edit": True, "delete": True}
    reqs = (
        ("GET", ROTA, None),
        ("POST", ROTA, {"nome": "Z", "tipo": "despesa"}),
        ("PATCH", f"{ROTA}/{uuid4()}", {"nome": "Z"}),
        ("DELETE", f"{ROTA}/{uuid4()}", None),
        ("POST", f"{ROTA}/excluir-varios", {"ids": [str(uuid4())]}),
    )
    for permissoes in (
        {"cadastro": tudo, "cadastro_produtos": tudo},
        {"financeiro_pagar": tudo, "financeiro_receber": tudo, "valuation": tudo},
    ):
        auth_as(await make_user(role=UserRole.USER, permissions=permissoes))
        for metodo, url, corpo in reqs:
            r = await client.request(metodo, url, json=corpo)
            assert r.status_code == 403 and r.json()["detail"]["code"] == "admin_only", (
                permissoes,
                metodo,
                url,
            )
    await _admin(make_user, auth_as)
    assert (await client.get(ROTA)).status_code == 200


async def test_historico_por_acao(client, db, make_user):
    # M-1116 (19/12/2026): a aba virou a subaba Categoria de Cadastros › Financeiro › Contas; o nome
    # de antes, nos registros antigos, sai com o de hoje (TELAS_RENOMEADAS).
    tela = "Cadastros › Financeiro › Contas › Categoria"
    assert nomes.tela_de_hoje("Cadastros › Financeiro › Categoria") == tela
    assert nomes.tela_da_api(ROTA) == tela
    assert nomes.tela_da_api(f"{ROTA}/excluir-varios") == tela
    assert nomes.tela_da_pagina("/cadastros/financeiro-categoria") == tela
    assert nomes.tela_da_pagina("/cadastros/financeiro-cliente") == (
        "Cadastros › Financeiro › Cliente"
    )
    assert nomes.TABELAS["financeiro_categorias"] == (
        "Categoria financeira (Cadastros › Financeiro)"
    )
    assert nomes.nome_campo("parent_id", "financeiro_categorias") == "Grupo"
    assert nomes.nome_campo("grupo_id", "financeiro_categorias") == "Grupo"
    assert nomes.nome_campo("tipo_id", "financeiro_categorias") == "Tipo"
    assert nomes.nome_campo("tipo", "financeiro_categorias") == "Tipo"
    assert nomes.nome_campo("ativa", "financeiro_categorias") == "Ativa"
    assert not historico_sql.EXCLUIDAS.search("financeiro_categorias")
    assert nomes.FRASES[("POST", ROTA)] == "cadastrou uma categoria financeira"
    assert nomes.FRASES[("PATCH", f"{ROTA}/{{categoria_id}}")] == "alterou uma categoria financeira"
    assert (
        nomes.FRASES[("DELETE", f"{ROTA}/{{categoria_id}}")] == "excluiu uma categoria financeira"
    )

    # Com o login de verdade (é ele que marca a pessoa na transação): cada ação vira um evento com a
    # frase e o antes/depois do gatilho; o "só conferir" da lixeira não fica.
    await db.execute(delete(HistoricoEvento))
    await db.commit()
    eu = await make_user(role=UserRole.ADMIN)
    token, _exp, _jti = issue_session_token(sub=eu.open_id, role=eu.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    grupo = (await client.post(ROTA, json={"nome": "Taxa", "tipo": "despesa"})).json()["id"]
    r = await client.post(ROTA, json={"nome": "BANCO", "tipo": "despesa", "parent_id": grupo})
    assert r.status_code == 201, r.text
    filha = r.json()["id"]
    grupo_taxa = r.json()["grupo_id"]
    assert (await client.patch(f"{ROTA}/{filha}", json={"ativa": False})).status_code == 200
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [filha], "so_conferir": True})
    assert r.status_code == 200
    assert (await client.delete(f"{ROTA}/{filha}")).status_code == 204
    await db.commit()

    eventos = (
        await db.execute(
            select(HistoricoEvento.acao, HistoricoEvento.tela, HistoricoEvento.ator_id).order_by(
                HistoricoEvento.id
            )
        )
    ).all()
    assert [(e[0], e[1], str(e[2])) for e in eventos] == [
        ("cadastrou uma categoria financeira", tela, str(eu.id)),
        ("cadastrou uma categoria financeira", tela, str(eu.id)),
        ("alterou uma categoria financeira", tela, str(eu.id)),
        ("excluiu uma categoria financeira", tela, str(eu.id)),
    ]
    gravadas = (
        await db.execute(
            select(
                HistoricoAlteracao.operacao,
                HistoricoAlteracao.antes,
                HistoricoAlteracao.depois,
            )
            .where(HistoricoAlteracao.tabela == "financeiro_categorias")
            .order_by(HistoricoAlteracao.id)
        )
    ).all()
    assert [g[0] for g in gravadas] == ["I", "I", "U", "D"]
    # M-1115: o grupo Taxa do cadastro (a categoria Taxa da tela de antes virou o grupo de
    # nome igual).
    assert gravadas[1][2]["grupo_id"] == grupo_taxa
    assert (gravadas[2][1]["ativa"], gravadas[2][2]["ativa"]) == (True, False)


SENHA = "t" * 64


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


async def test_ia_do_gerente_le_inclui_com_aviso_e_nao_altera_nem_exclui(client, db, gerentao):
    # As tabelas: alterar, excluir e a lixeira são só do Eduardo; incluir tem aviso.
    for rota in (
        "PATCH /api/financeiro/categorias/{categoria_id}",
        "DELETE /api/financeiro/categorias/{categoria_id}",
        "POST /api/financeiro/categorias/excluir-varios",
    ):
        assert gerente_rotas.BLOQUEADAS[rota] == "dinheiro", rota
        assert rota not in gerente_rotas.CUIDADOS
    assert gerente_rotas.CUIDADOS["POST /api/financeiro/categorias"][0] == "financeiro"
    assert "GET /api/financeiro/categorias" not in gerente_rotas.BLOQUEADAS

    c = FinanceiroCategoria(nome="Imposto", tipo_id=await cat_apoio.tipo_id(db, "despesa"))
    db.add(c)
    await db.commit()
    h = {"X-Gerente-Token": SENHA}
    # Lê.
    r = await client.get(ROTA, headers=h)
    assert r.status_code == 200, r.text
    assert [x["nome"] for x in r.json()] == ["Imposto"]
    # Não altera nem exclui (nem pela lixeira).
    for metodo, url, corpo in (
        ("PATCH", f"{ROTA}/{c.id}", {"ativa": False}),
        ("DELETE", f"{ROTA}/{c.id}", None),
        ("POST", f"{ROTA}/excluir-varios", {"ids": [str(c.id)]}),
    ):
        r = await client.request(metodo, url, headers=h, json=corpo)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "so_o_eduardo", (metodo, url)
    assert gerente_regras.bloqueio("DELETE", f"{ROTA}/{c.id}")
    # Inclui só depois do aviso e do código daquela ação.
    corpo = {"nome": "Seguro", "tipo": "despesa"}
    aviso = await client.post(ROTA, headers=h, json=corpo)
    assert aviso.status_code == 428, aviso.text
    codigo = aviso.json()["detail"]["confirmacao"]
    r = await client.post(
        ROTA,
        headers={
            **h,
            "X-Gerente-Confirma": codigo,
            "X-Gerente-Motivo": quote("O Eduardo pediu no chat de hoje"),
        },
        json=corpo,
    )
    assert r.status_code == 201, r.text
    db.expire_all()
    restam = {x.nome: x.ativa for x in (await db.scalars(select(FinanceiroCategoria))).all()}
    assert restam == {"Imposto": True, "Seguro": True}
    assert UUID(r.json()["id"])
