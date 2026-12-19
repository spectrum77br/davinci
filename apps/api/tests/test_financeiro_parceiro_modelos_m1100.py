"""M-1100 (Financeiro passo 3, 18/12/2026, prévias 189/190): o Parceiro modelo.

Cobre o texto do pedido:
1. a migration 0701 (num schema rascunho, carregada do arquivo): junta os modelos com o mesmo nome
   sem diferenciar maiúscula (fica o do papel fornecedor; empate: o mais antigo), reaponta
   `financeiro_agentes.modelo_id` antes de apagar a sobra, tira o CHECK/índice/coluna do papel,
   cria o único em lower(nome) e a `categoria_id` (FK RESTRICT, com índice); a carga "fabricante" →
   Compras › IMPORTADO (pelo nome e pelo grupo; não achou = vazio e a linha do log); NÃO marca o
   Histórico; PARA com chave nova fora da lista; o downgrade recusa;
2. as rotas /api/financeiro/parceiro-modelos (só administrador): A–Z, `usos`, `categoria_id` e
   `categoria_nome` com o grupo; nome repetido 409; categoria inexistente ou inativa 422; a já
   gravada e depois desativada segue aparecendo; em uso não sai ("Em uso em 1 parceiro.");
3. as rotas antigas /agente-modelos/{papel} respondem igual, sem filtrar o papel; o parceiro de
   qualquer papel escolhe qualquer modelo; a lista de parceiros traz `modelo_categoria_id`;
4. a categoria usada como Categoria sugerida não sai (conta como "em uso");
5. o Histórico (nomes) e as chaves do Gerente.

Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import nomes
from app.historico import sql as historico_sql
from app.models import Base, UserRole
from app.models.financeiro_contas import (
    FinanceiroAgente,
    FinanceiroAgenteModelo,
    FinanceiroCategoria,
)
from app.services import gerente_rotas
from tests import financeiro_categoria_apoio as cat_apoio

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0701_financeiro_parceiro_modelos.py"
ROTA = "/api/financeiro/parceiro-modelos"
TUDO = {"view": True, "edit": True, "delete": True}


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0701_m1100", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _limpar(db: AsyncSession) -> None:
    await db.execute(update(FinanceiroAgente).values(modelo_id=None))
    await db.execute(delete(FinanceiroAgente))
    await db.execute(delete(FinanceiroAgenteModelo))
    await db.execute(delete(FinanceiroCategoria).where(FinanceiroCategoria.grupo_id.is_not(None)))
    await db.execute(delete(FinanceiroCategoria))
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


# ============================================================== 1. a migration 0701


def test_0701_na_corrente_e_regras_puras():
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0701_financeiro_parceiro_modelos",
        "0700_financeiro_parceiros",
    )
    texto = _MIGRATION.read_text(encoding="utf-8")
    assert "SET LOCAL lock_timeout = '5s'" in texto
    # Junção e carga ficam no log, não no Histórico (não marca a pessoa da transação).
    assert "set_config('davinci.ator'" not in texto
    # Uma corrente só: depois desta vem só a 0702 (os campos novos da conta, M-1101).
    apontam = [
        p.name
        for p in _MIGRATION.parent.glob("*.py")
        if '"0701_financeiro_parceiro_modelos"' in p.read_text(encoding="utf-8")
        and "down_revision" in p.read_text(encoding="utf-8")
        and p != _MIGRATION
    ]
    assert apontam == ["0702_financeiro_contas_campos.py"]
    m = [
        {"id": "a", "papel": "cliente", "nome": "Fabricante", "created_at": 1},
        {"id": "b", "papel": "fornecedor", "nome": "fabricante", "created_at": 2},
        {"id": "c", "papel": "cliente", "nome": "Varejo", "created_at": 1},
        {"id": "d", "papel": "cliente", "nome": "atacado", "created_at": 1},
        {"id": "e", "papel": "cliente", "nome": "ATACADO", "created_at": 2},
    ]
    assert [[x["id"] for x in g] for g in mod.grupos(m)] == [["d", "e"], ["b", "a"]]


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


def _uid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


async def _rascunho_de_antes(db: AsyncSession, modelo: str, r: str) -> None:
    """A estrutura de antes da 0701 (a da produção em 18/12/2026, conferida por SELECT só
    leitura): os modelos com o papel; a financeiro_agentes só com o que a 0701 toca."""
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    for comando in historico_sql.funcoes(r):
        await db.execute(text(comando))
    for tabela in ("historico_alteracao", "financeiro_categorias", "financeiro_agente_modelos"):
        await db.execute(
            text(f'CREATE TABLE "{r}".{tabela} (LIKE "{modelo}".{tabela} INCLUDING ALL)')
        )
    # M-1115: a categoria como era antes da 0711 (o grupo = outra categoria, o tipo da lista fixa).
    await cat_apoio.categorias_de_antes_da_0711(db, r)
    mo = f'"{r}".financeiro_agente_modelos'
    for (indice,) in (
        await db.execute(
            text(
                "SELECT indexname FROM pg_indexes WHERE schemaname = :s AND tablename = "
                "'financeiro_agente_modelos' AND indexname NOT LIKE '%pkey'"
            ),
            {"s": r},
        )
    ).all():
        await db.execute(text(f'DROP INDEX "{r}"."{indice}"'))
    for comando in (
        f"ALTER TABLE {mo} DROP COLUMN categoria_id",
        f"ALTER TABLE {mo} ADD COLUMN papel text NOT NULL",
        f"ALTER TABLE {mo} ADD CONSTRAINT ck_financeiro_agente_modelos_papel_valido "
        "CHECK (papel IN ('fornecedor', 'cliente'))",
        f"CREATE UNIQUE INDEX uq_financeiro_agente_modelos_papel_nome ON {mo} (papel, lower(nome))",
        historico_sql.criar_gatilho(r, "financeiro_agente_modelos"),
        f'CREATE TABLE "{r}".financeiro_agentes (id uuid PRIMARY KEY, '
        f"modelo_id uuid REFERENCES {mo} (id) ON DELETE RESTRICT, updated_at timestamptz)",
    ):
        await db.execute(text(comando))
    await db.commit()


async def _semear(db: AsyncSession, r: str) -> None:
    for n, papel, nome, dia in (
        (1, "cliente", "Fabricante", 1),
        (2, "fornecedor", "fabricante", 2),
        (3, "cliente", "Varejo", 1),
        (4, "cliente", "atacado", 1),
        (5, "fornecedor", "ATACADO", 2),  # o fornecedor fica, mesmo mais novo
    ):
        await db.execute(
            text(
                f'INSERT INTO "{r}".financeiro_agente_modelos (id, papel, nome, created_at, '
                "updated_at) VALUES (:id, :papel, :nome, "
                "make_timestamptz(2026, 12, :dia, 8, 0, 0), now())"
            ),
            {"id": _uid(n), "papel": papel, "nome": nome, "dia": dia},
        )
    for n, modelo in ((11, 1), (12, 5), (13, 4), (14, 3), (15, None)):
        await db.execute(
            text(f'INSERT INTO "{r}".financeiro_agentes (id, modelo_id) VALUES (:id, :m)'),
            {"id": _uid(n), "m": _uid(modelo) if modelo else None},
        )
    ca = f'"{r}".financeiro_categorias'
    for n, nome, pai in (
        (21, "Compras", None),
        (22, "IMPORTADO", 21),
        (23, "Outros", None),
        (24, "importado", 23),  # o mesmo nome em outro grupo: não é esta
    ):
        await db.execute(
            text(
                f"INSERT INTO {ca} (id, nome, tipo, parent_id) VALUES (:id, :nome, 'despesa', :pai)"
            ),
            {"id": _uid(n), "nome": nome, "pai": _uid(pai) if pai else None},
        )
    await db.commit()


async def test_0701_junta_reaponta_carga_e_fica_igual_ao_model(db: AsyncSession, capsys):
    mod = _carregar()
    modelo = Base.metadata.schema
    r = f"{modelo}_m0701"
    await _rascunho_de_antes(db, modelo, r)
    await _semear(db, r)
    mo = f'"{r}".financeiro_agente_modelos'

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    mod.SCHEMA = r
    try:
        # PARA: chave nova para os modelos fora da lista; nada muda.
        await db.execute(
            text(f'CREATE TABLE "{r}".outra (id uuid PRIMARY KEY, m uuid REFERENCES {mo})')
        )
        await db.commit()
        with pytest.raises(RuntimeError, match="fora da lista de repontar"):
            await (await db.connection()).run_sync(_rodar, "upgrade")
        await db.rollback()
        await db.execute(text(f'DROP TABLE "{r}".outra'))
        await db.commit()
        assert (await db.execute(text(f"SELECT count(*) FROM {mo}"))).scalar_one() == 5

        await (await db.connection()).run_sync(_rodar, "upgrade")
        await db.commit()
        log = capsys.readouterr().out
        assert (
            "[0701] parceiro modelo: 5 modelos, 2 grupo(s) juntado(s), 2 sobra(s) apagada(s), "
            "2 parceiro(s) repontado(s)"
        ) in log
        assert "[0701] carga: modelo “fabricante” → Compras › IMPORTADO" in log

        # Ficam 2 e 5 (os fornecedores) e 3; a carga achou a do grupo Compras.
        ficam = {
            str(i): (n, str(c) if c else None)
            for i, n, c in (
                await db.execute(text(f"SELECT id, nome, categoria_id FROM {mo}"))
            ).all()
        }
        assert ficam == {
            _uid(2): ("fabricante", _uid(22)),
            _uid(3): ("Varejo", None),
            _uid(5): ("ATACADO", None),
        }
        agentes = {
            str(i): str(m) if m else None
            for i, m in (
                await db.execute(text(f'SELECT id, modelo_id FROM "{r}".financeiro_agentes'))
            ).all()
        }
        assert agentes == {
            _uid(11): _uid(2),
            _uid(12): _uid(5),
            _uid(13): _uid(5),
            _uid(14): _uid(3),
            _uid(15): None,
        }
        # Nada no Histórico (a migration não marca a pessoa).
        assert (
            await db.execute(text(f'SELECT count(*) FROM "{r}".historico_alteracao'))
        ).scalar_one() == 0

        # A estrutura: igual à do model.
        feito = await _catalogo(db, r, "financeiro_agente_modelos")
        do_model = await _catalogo(db, modelo, "financeiro_agente_modelos")
        assert feito["colunas"] == do_model["colunas"]
        assert "papel" not in {c[0] for c in feito["colunas"]}
        sem_pk = {k: v for k, v in feito["constraints"].items() if v[0] != "p"}
        assert sem_pk == {k: v for k, v in do_model["constraints"].items() if v[0] != "p"}
        fk = "fk_financeiro_agente_modelos_categoria_id_financeiro_categorias"
        assert sem_pk[fk] == (
            "f",
            "FOREIGN KEY (categoria_id) REFERENCES financeiro_categorias(id) ON DELETE RESTRICT",
        )
        for indice in (
            "uq_financeiro_agente_modelos_nome",
            "ix_financeiro_agente_modelos_categoria_id",
        ):
            assert feito["indices"][indice] == do_model["indices"][indice], indice
        assert "uq_financeiro_agente_modelos_papel_nome" not in feito["indices"]
        gatilho = (
            await db.execute(
                text(
                    "SELECT count(*) FROM pg_trigger WHERE tgname = 'historico_captura' "
                    f"AND tgrelid = '{mo}'::regclass"
                )
            )
        ).scalar_one()
        assert gatilho == 1
        # O nome é único na tabela (sem o papel); a categoria usada não sai.
        with pytest.raises(Exception, match="uq_financeiro_agente_modelos_nome"):  # noqa: PT011
            async with db.begin_nested():
                await db.execute(
                    text(
                        f"INSERT INTO {mo} (id, nome, created_at, updated_at) "
                        "VALUES (gen_random_uuid(), 'VAREJO', now(), now())"
                    )
                )
        with pytest.raises(Exception, match=fk):  # noqa: PT011
            async with db.begin_nested():
                await db.execute(
                    text(f'DELETE FROM "{r}".financeiro_categorias WHERE id = :id'),
                    {"id": _uid(22)},
                )
        await db.commit()

        # A carga sem a categoria (ou sem o modelo): fica vazio e o log diz.
        await db.execute(text(f"UPDATE {mo} SET categoria_id = NULL"))
        await db.execute(
            text(f'DELETE FROM "{r}".financeiro_categorias WHERE parent_id IS NOT NULL')
        )
        await db.commit()

        def _carga(conn) -> str:
            return mod._carga(conn)

        assert await (await db.connection()).run_sync(_carga) == (
            "categoria Compras › IMPORTADO não encontrada: o modelo “fabricante” fica sem"
            " Categoria sugerida"
        )
        await db.execute(
            text(
                f'INSERT INTO "{r}".financeiro_categorias (id, nome, tipo, parent_id) '
                "VALUES (:id, 'Importado', 'despesa', :pai)"
            ),
            {"id": _uid(25), "pai": _uid(21)},
        )
        await db.execute(text(f"UPDATE {mo} SET nome = 'Fábrica' WHERE id = :id"), {"id": _uid(2)})
        assert await (await db.connection()).run_sync(_carga) == (
            "modelo “fabricante” não encontrado: nenhuma Categoria sugerida gravada"
        )
        await db.rollback()

        # O downgrade recusa.
        with pytest.raises(RuntimeError, match=r"\[0701\] não desce"):
            await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.rollback()
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


# ============================================================== 2. as rotas


async def _categorias(db: AsyncSession) -> dict[str, str]:
    despesa = await cat_apoio.tipo_id(db, "despesa")
    compras = FinanceiroCategoria(nome="Compras", tipo_id=despesa)
    outros = FinanceiroCategoria(nome="Outros", tipo_id=despesa, ativa=False)
    db.add_all([compras, outros])
    await db.flush()
    # M-1115: o grupo é o cadastro do Grupo (antes, a categoria Compras).
    importado = FinanceiroCategoria(
        nome="IMPORTADO", tipo_id=despesa, grupo_id=await cat_apoio.grupo_id(db, "Compras")
    )
    frete = FinanceiroCategoria(nome="Frete", tipo_id=despesa)
    db.add_all([importado, frete])
    await db.commit()
    return {
        "compras": str(compras.id),
        "importado": str(importado.id),
        "frete": str(frete.id),
        "inativa": str(outros.id),
    }


async def test_rotas_az_categoria_repetido_em_uso_e_lixeira(client, db, make_user, auth_as):
    cat = await _categorias(db)
    await _admin(make_user, auth_as)
    r = await client.post(ROTA, json={"nome": " fabricante ", "categoria_id": cat["importado"]})
    assert r.status_code == 201, r.text
    fab = r.json()
    assert "papel" not in fab
    assert (fab["nome"], fab["categoria_id"], fab["categoria_nome"], fab["usos"]) == (
        "fabricante",
        cat["importado"],
        "Compras › IMPORTADO",
        0,
    )
    # Sem categoria (opcional); a categoria sem grupo sai só com o nome.
    for nome, categoria in (("beta", None), ("Alfa", cat["frete"])):
        r = await client.post(ROTA, json={"nome": nome, "categoria_id": categoria})
        assert r.status_code == 201, r.text
    # Nome repetido (sem maiúscula) na tabela inteira.
    r = await client.post(ROTA, json={"nome": "FABRICANTE"})
    assert (r.status_code, r.json()["detail"]) == (
        409,
        {
            "code": "modelo_repetido",
            "mensagem": "Já existe uma categoria de parceiro com este nome.",
        },
    )
    # Categoria que não existe ou inativa.
    for categoria in (str(uuid4()), cat["inativa"]):
        r = await client.post(ROTA, json={"nome": "Novo", "categoria_id": categoria})
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["mensagem"] == "Categoria não encontrada."
    # A–Z sem diferenciar maiúscula, com a categoria e o grupo.
    lista = (await client.get(ROTA)).json()
    assert [(x["nome"], x["categoria_nome"]) for x in lista] == [
        ("Alfa", "Frete"),
        ("beta", None),
        ("fabricante", "Compras › IMPORTADO"),
    ]
    # A já gravada e depois desativada segue aparecendo; renomear sem mandar a categoria a mantém.
    await db.execute(
        update(FinanceiroCategoria)
        .where(FinanceiroCategoria.nome == "IMPORTADO")
        .values(ativa=False)
    )
    await db.commit()
    r = await client.patch(f"{ROTA}/{fab['id']}", json={"nome": "Fabricante"})
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()["categoria_nome"]) == ("Fabricante", "Compras › IMPORTADO")
    r = await client.patch(f"{ROTA}/{fab['id']}", json={"nome": "Fabricante", "categoria_id": None})
    assert (r.status_code, r.json()["categoria_id"]) == (200, None)
    r = await client.patch(
        f"{ROTA}/{fab['id']}", json={"nome": "Fabricante", "categoria_id": cat["importado"]}
    )
    assert r.status_code == 422, "a desativada não se escolhe de novo"
    r = await client.patch(
        f"{ROTA}/{fab['id']}", json={"nome": "Fabricante", "categoria_id": cat["frete"]}
    )
    assert r.status_code == 200 and r.json()["categoria_nome"] == "Frete"

    # Em uso: um parceiro de qualquer papel escolhe qualquer modelo; a lista traz a categoria.
    parceiro = FinanceiroAgente(papel="cliente", nome="parceiro um")
    db.add(parceiro)
    await db.commit()
    r = await client.patch(
        f"/api/financeiro/parceiros/{parceiro.id}", json={"modelo_id": fab["id"]}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["modelo_nome"], r.json()["modelo_categoria_id"]) == (
        "Fabricante",
        cat["frete"],
    )
    linha = (await client.get("/api/financeiro/parceiros")).json()[0]
    assert linha["modelo_categoria_id"] == cat["frete"]
    assert next(x for x in (await client.get(ROTA)).json() if x["id"] == fab["id"])["usos"] == 1
    r = await client.delete(f"{ROTA}/{fab['id']}")
    assert (r.status_code, r.json()["detail"]["mensagem"]) == (409, "Em uso em 1 parceiro.")
    beta = next(x for x in lista if x["nome"] == "beta")["id"]
    r = await client.post(
        f"{ROTA}/excluir-varios", json={"ids": [fab["id"], beta], "so_conferir": True}
    )
    assert r.json()["detalhes"] == {fab["id"]: "em uso em 1 parceiro", beta: "sem uso"}
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [fab["id"], beta]})
    assert r.json()["excluidos"] == [beta]
    assert (await client.delete(f"{ROTA}/{uuid4()}")).status_code == 404

    # A categoria que é Categoria sugerida não sai (conta como "em uso"). M-1117: a frase diz
    # "Categoria de contas sugerida" e "categoria de parceiro".
    r = await client.delete(f"/api/financeiro/categorias/{cat['frete']}")
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["mensagem"] == (
        "É a Categoria de contas sugerida de 2 categorias de parceiro; troque a categoria de"
        " contas sugerida delas antes ou desative."
    )
    r = await client.post(
        "/api/financeiro/categorias/excluir-varios",
        json={"ids": [cat["frete"]], "so_conferir": True},
    )
    assert r.json()["detalhes"] == {
        cat["frete"]: "categoria de contas sugerida de 2 categorias de parceiro"
    }


async def test_rotas_antigas_sem_papel_e_so_administrador(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    r = await client.post("/api/financeiro/agente-modelos/cliente", json={"nome": "Varejo"})
    assert r.status_code == 201, r.text
    r = await client.post(ROTA, json={"nome": "Atacado"})
    novo = r.json()["id"]
    for papel in ("cliente", "fornecedor"):
        lista = (await client.get(f"/api/financeiro/agente-modelos/{papel}")).json()
        assert [x["nome"] for x in lista] == ["Atacado", "Varejo"], papel
    r = await client.patch(
        f"/api/financeiro/agente-modelos/fornecedor/{novo}", json={"nome": "Atacado 2"}
    )
    assert r.status_code == 200 and r.json()["nome"] == "Atacado 2"
    r = await client.post("/api/financeiro/agente-modelos/fornecedor", json={"nome": "varejo"})
    assert r.status_code == 409

    # Só o administrador (mesmo com tudo na Pagar e na Receber).
    auth_as(await make_user(permissions={"financeiro_pagar": TUDO, "financeiro_receber": TUDO}))
    for metodo, url, corpo in (
        ("GET", ROTA, None),
        ("POST", ROTA, {"nome": "X"}),
        ("PATCH", f"{ROTA}/{novo}", {"nome": "Y"}),
        ("DELETE", f"{ROTA}/{novo}", None),
        ("POST", f"{ROTA}/excluir-varios", {"ids": [novo]}),
    ):
        r = await client.request(metodo, url, json=corpo)
        assert r.status_code == 403, (metodo, url, r.text)
    assert len((await db.scalars(select(FinanceiroAgenteModelo))).all()) == 2


def test_historico_e_chaves_do_gerente():
    # M-1117 (19/12/2026): o Parceiro modelo virou a subaba Categoria de Cadastros › Financeiro ›
    # Parceiro (a categoria de parceiro); o nome de antes, nos registros antigos, sai com o de hoje.
    tela = "Cadastros › Financeiro › Parceiro › Categoria"
    assert nomes.tela_da_api(ROTA) == tela
    assert nomes.tela_da_api(f"{ROTA}/excluir-varios") == tela
    assert nomes.tela_da_pagina("/cadastros/financeiro-parceiro-modelo") == tela
    assert nomes.tela_de_hoje("Cadastros › Financeiro › Parceiro modelo") == tela
    assert nomes.tela_da_pagina("/cadastros/financeiro-parceiro") == (
        "Cadastros › Financeiro › Parceiro"
    )
    assert nomes.nome_tabela("financeiro_agente_modelos") == (
        "Categoria de parceiro (Cadastros › Financeiro)"
    )
    assert nomes.nome_campo("categoria_id", "financeiro_agente_modelos") == (
        "Categoria de contas sugerida"
    )
    assert nomes.nome_campo("modelo_id", "financeiro_agentes") == "Categoria"
    # Os nomes antigos ficam (registros de antes).
    assert nomes.tela_da_api("/api/financeiro/agente-modelos/cliente") == (
        "Cadastros › Financeiro › Cliente modelo"
    )
    for rota in (
        "DELETE /api/financeiro/parceiro-modelos/{modelo_id}",
        "POST /api/financeiro/parceiro-modelos/excluir-varios",
        # As antigas ficam.
        "DELETE /api/financeiro/agente-modelos/{papel}/{modelo_id}",
        "POST /api/financeiro/agente-modelos/{papel}/excluir-varios",
    ):
        assert gerente_rotas.CUIDADOS[rota][0] == "apaga", rota
