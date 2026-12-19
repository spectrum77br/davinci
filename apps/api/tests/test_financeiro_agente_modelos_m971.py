"""M-971 (Prévia 171, 16/12/2026): Cadastros › Financeiro › Cliente modelo e Fornecedor modelo.

Cobre:
- a migration 0675 (num schema rascunho, carregada do arquivo): cria a tabela igual ao model, com o
  gatilho do Histórico, nasce VAZIA, põe `financeiro_agentes.modelo_id` vazia com a FK RESTRICT e o
  índice, não muda dado; o downgrade recusa com modelo cadastrado e, vazia, volta como era;
- /api/financeiro/agente-modelos/{papel}: A–Z com o uso, incluir, renomear, nome repetido no mesmo
  papel (409, sem diferenciar maiúscula), o mesmo nome no outro papel pode; excluir de vez; em uso
  recusado ("em uso em 3 clientes", um e na lixeira, com o "só conferir");
- /api/financeiro/agentes/{papel}: modelo_id entra (POST e PATCH), o GET traz modelo_nome, modelo do
  outro papel ou inexistente = 422 "Modelo não encontrado.", null tira o modelo, o PATCH sem
  modelo_id não mexe nele;
- só administrador em tudo (403);
- o Histórico (os nomes e o evento) e as regras do Gerentão (as rotas que apagam).

M-1100 (18/12/2026): o modelo virou o Parceiro modelo, SEM papel (migration 0701). As rotas antigas
ficam e respondem como as novas: o mesmo nome no outro papel é repetido, qualquer parceiro usa
qualquer modelo e o uso conta todos ("em uso em 3 parceiros"). O resto está em
tests/test_financeiro_parceiro_modelos_m1100.py.

A tabela nova não está no `_wipe` do conftest (arquivo de outros): a fixture daqui limpa (antes,
tira o modelo dos cadastros, que o `_wipe` apaga depois). Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import nomes
from app.historico import sql as historico_sql
from app.models import Base, HistoricoAlteracao, HistoricoEvento, UserRole
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroAgenteModelo
from app.security.jwt import issue_session_token
from app.services import gerente_rotas

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0675_financeiro_agente_modelos.py"
MOD_CLI = "/api/financeiro/agente-modelos/cliente"
MOD_FORN = "/api/financeiro/agente-modelos/fornecedor"
CLI = "/api/financeiro/agentes/cliente"
FORN = "/api/financeiro/agentes/fornecedor"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0675_m971", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _limpar(db: AsyncSession) -> None:
    await db.execute(update(FinanceiroAgente).values(modelo_id=None))
    await db.execute(delete(FinanceiroAgenteModelo))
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


# ============================================================== migration 0675


def test_0675_na_corrente_e_so_cria():
    mod = _carregar()
    assert mod.revision == "0675_financeiro_agente_modelos"
    assert mod.down_revision == "0674_historico_primeira_alteracao"
    assert (mod.MODELOS, mod.AGENTES) == ("financeiro_agente_modelos", "financeiro_agentes")
    fonte = _MIGRATION.read_text(encoding="utf-8")
    codigo = fonte.split('"""', 2)[2]  # sem o docstring (que explica o que NÃO faz)
    codigo = "\n".join(linha.split("#")[0] for linha in codigo.splitlines())
    subida = codigo.split("def downgrade")[0]
    # Nada de mudar dado: nem UPDATE, nem DELETE, nem linha nova (a tabela nasce vazia).
    assert not re.search(
        r"\bUPDATE\s+\S+\s+SET\b|\bDELETE\s+FROM\b|\bINSERT\s+INTO\b|bulk_insert|\bDROP\b"
        r"|op\.(alter_column|drop_column|drop_table)",
        subida,
    )
    assert "SET LOCAL lock_timeout = '5s'" in subida
    assert subida.count("CREATE TRIGGER historico_captura") == 1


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


def _sem(catalogo: dict, colunas: set[str], nomes: set[str]) -> dict:
    """O catálogo sem as colunas e sem as constraints/índices pelo nome."""
    return {
        "colunas": [c for c in catalogo["colunas"] if c[0] not in colunas],
        "constraints": [c for c in catalogo["constraints"] if c[0] not in nomes],
        "indices": [i for i in catalogo["indices"] if i[0] not in nomes],
    }


async def test_0675_igual_ao_model_vazia_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0675"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for comando in historico_sql.funcoes(rascunho):
        await db.execute(text(comando))
    # A financeiro_agentes como está hoje na produção: a do model sem a coluna nova (o LIKE não
    # copia FK; o índice da coluna sai com ela), com dois cadastros.
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".financeiro_agentes '
            f'(LIKE "{modelo}".financeiro_agentes INCLUDING ALL)'
        )
    )
    await db.execute(text(f'ALTER TABLE "{rascunho}".financeiro_agentes DROP COLUMN modelo_id'))
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".financeiro_agentes (id, papel, nome) VALUES '
            "(gen_random_uuid(), 'cliente', 'Cliente A'), "
            "(gen_random_uuid(), 'fornecedor', 'Fornecedor B')"
        )
    )
    antes = await _catalogo(db, rascunho, "financeiro_agentes")
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    mod.SCHEMA = rascunho
    try:
        await (await db.connection()).run_sync(_rodar, "upgrade")
        await db.commit()
        feito = await _catalogo(db, rascunho, "financeiro_agente_modelos")
        assert feito["colunas"], "a migration não criou a tabela"
        # M-1100: o model de hoje é o da 0701 (sem o papel, com a Categoria sugerida); tirando
        # isso dos dois lados, a 0675 cria igual.
        assert ("papel", "text", "NO", None) in feito["colunas"]
        assert _sem(
            feito,
            {"papel"},
            {
                "ck_financeiro_agente_modelos_papel_valido",
                "uq_financeiro_agente_modelos_papel_nome",
            },
        ) == _sem(
            await _catalogo(db, modelo, "financeiro_agente_modelos"),
            {"categoria_id"},
            {
                "fk_financeiro_agente_modelos_categoria_id_financeiro_categorias",
                "uq_financeiro_agente_modelos_nome",
                "ix_financeiro_agente_modelos_categoria_id",
            },
        )
        gatilho = (
            await db.execute(
                text(
                    "SELECT count(*) FROM pg_trigger WHERE tgname = 'historico_captura' "
                    f"AND tgrelid = '\"{rascunho}\".financeiro_agente_modelos'::regclass"
                )
            )
        ).scalar_one()
        assert gatilho == 1
        # A coluna nova, a FK (RESTRICT) e o índice: iguais aos do model.
        agentes = await _catalogo(db, rascunho, "financeiro_agentes")
        do_model = await _catalogo(db, modelo, "financeiro_agentes")
        assert ("modelo_id", "uuid", "YES", None) in agentes["colunas"]
        assert agentes["colunas"] == do_model["colunas"]
        indice = "ix_financeiro_agentes_modelo_id"
        assert dict(agentes["indices"])[indice] == dict(do_model["indices"])[indice]
        fk = {c[0]: c[2] for c in agentes["constraints"]}
        assert fk["fk_financeiro_agentes_modelo_id_financeiro_agente_modelos"] == (
            "FOREIGN KEY (modelo_id) REFERENCES financeiro_agente_modelos(id) ON DELETE RESTRICT"
        )
        # Nasce vazia; os cadastros de hoje ficam sem modelo.
        vazia = f'SELECT count(*) FROM "{rascunho}".financeiro_agente_modelos'
        assert (await db.execute(text(vazia))).scalar_one() == 0
        sem = f'SELECT count(*) FROM "{rascunho}".financeiro_agentes WHERE modelo_id IS NULL'
        assert (await db.execute(text(sem))).scalar_one() == 2
        # Único no papel sem diferenciar maiúscula; outro papel pode; vazio e papel errado não.
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".financeiro_agente_modelos (papel, nome) '
                "VALUES ('cliente', 'Loja')"
            )
        )
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".financeiro_agente_modelos (papel, nome) '
                "VALUES ('fornecedor', 'loja')"
            )
        )
        for sql in (
            "INSERT INTO {s}.financeiro_agente_modelos (papel, nome) VALUES ('cliente', 'LOJA')",
            "INSERT INTO {s}.financeiro_agente_modelos (papel, nome) VALUES ('cliente', '  ')",
            "INSERT INTO {s}.financeiro_agente_modelos (papel, nome) VALUES ('outro', 'X')",
        ):
            with pytest.raises(Exception):  # noqa: B017, PT011
                async with db.begin_nested():
                    await db.execute(text(sql.format(s=f'"{rascunho}"')))
        # O modelo em uso não sai (RESTRICT).
        await db.execute(
            text(
                f'UPDATE "{rascunho}".financeiro_agentes SET modelo_id = (SELECT id FROM '
                f"\"{rascunho}\".financeiro_agente_modelos WHERE papel = 'cliente') "
                "WHERE papel = 'cliente'"
            )
        )
        with pytest.raises(Exception):  # noqa: B017, PT011
            async with db.begin_nested():
                await db.execute(
                    text(
                        f'DELETE FROM "{rascunho}".financeiro_agente_modelos '
                        "WHERE papel = 'cliente'"
                    )
                )
        await db.commit()

        # Com modelo cadastrado, o downgrade recusa e nada muda.
        with pytest.raises(RuntimeError, match="apagaria dado"):
            await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.rollback()
        assert (await db.execute(text(vazia))).scalar_one() == 2
        await db.execute(text(f'UPDATE "{rascunho}".financeiro_agentes SET modelo_id = NULL'))
        await db.execute(text(f'DELETE FROM "{rascunho}".financeiro_agente_modelos'))
        await db.commit()

        # Vazia, desce: a financeiro_agentes volta como era e a tabela nova some.
        await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.commit()
        assert await _catalogo(db, rascunho, "financeiro_agentes") == antes
        existe = (
            await db.execute(
                text("SELECT to_regclass(:t)"), {"t": f'"{rascunho}".financeiro_agente_modelos'}
            )
        ).scalar_one()
        assert existe is None
        # E sobe de novo.
        await (await db.connection()).run_sync(_rodar, "upgrade")
        await db.commit()
        assert await _catalogo(db, rascunho, "financeiro_agente_modelos") == feito
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ============================================================== os modelos


async def test_modelos_incluir_renomear_az_e_repetido(client, make_user, auth_as):
    await _admin(make_user, auth_as)
    assert (await client.get(MOD_CLI)).json() == []  # nasce vazio

    ids = {}
    for nome in ("  Varejo ", "atacado", "Marketplace"):
        r = await client.post(MOD_CLI, json={"nome": nome})
        assert r.status_code == 201, r.text
        # M-1100: sem papel.
        assert "papel" not in r.json() and r.json()["usos"] == 0
        ids[r.json()["nome"]] = r.json()["id"]
    assert set(ids) == {"Varejo", "atacado", "Marketplace"}  # sem espaços nas pontas

    lista = (await client.get(MOD_CLI)).json()
    assert [m["nome"] for m in lista] == ["atacado", "Marketplace", "Varejo"]  # A–Z sem caixa

    # Nome repetido no mesmo papel (sem diferenciar maiúscula): 409.
    for corpo in ({"nome": "VAREJO"}, {"nome": " varejo "}):
        r = await client.post(MOD_CLI, json=corpo)
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["mensagem"] == (
            "Já existe uma categoria de parceiro com este nome."  # M-1117
        )
    r = await client.patch(f"{MOD_CLI}/{ids['atacado']}", json={"nome": "varejo"})
    assert r.status_code == 409
    # M-1100: o mesmo nome pelo outro papel também é repetido (um cadastro só), e as duas listas
    # são a mesma.
    r = await client.post(MOD_FORN, json={"nome": "Varejo"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "modelo_repetido"
    assert (await client.get(MOD_FORN)).json() == (await client.get(MOD_CLI)).json()

    # Renomear (a caixa também conta como mudança).
    r = await client.patch(f"{MOD_CLI}/{ids['atacado']}", json={"nome": "Atacado"})
    assert r.status_code == 200 and r.json()["nome"] == "Atacado"
    # Vazio, comprido ou campo a mais: 422.
    for corpo in ({"nome": "   "}, {"nome": "x" * 61}, {"nome": "X", "papel": "fornecedor"}, {}):
        assert (await client.post(MOD_CLI, json=corpo)).status_code == 422, corpo
    assert (await client.post(MOD_CLI, json={"nome": "y" * 60})).status_code == 201
    # M-1100: o papel do caminho não filtra mais (o modelo se edita por qualquer um).
    forn = (await client.post(MOD_FORN, json={"nome": "Serviço"})).json()["id"]
    r = await client.patch(f"{MOD_CLI}/{forn}", json={"nome": "Serviços"})
    assert r.status_code == 200 and r.json()["nome"] == "Serviços"
    assert (await client.delete(f"{MOD_CLI}/{forn}")).status_code == 204
    assert (await client.patch(f"{MOD_CLI}/{uuid4()}", json={"nome": "Z"})).status_code == 404


async def test_corrida_no_nome_repetido_vira_409(client, make_user, auth_as, monkeypatch):
    """Dois salvamentos ao mesmo tempo com o mesmo nome: a conferência passa nos dois e o índice
    único barra o segundo; a resposta é a mesma recusa, não erro 500."""
    from app.routers import financeiro_agente_modelos as rota

    await _admin(make_user, auth_as)
    assert (await client.post(MOD_CLI, json={"nome": "Varejo"})).status_code == 201

    async def _nunca(*_a, **_k):
        return False

    monkeypatch.setattr(rota, "_ja_existe", _nunca)
    r = await client.post(MOD_CLI, json={"nome": "varejo"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "modelo_repetido"


async def test_agente_com_modelo(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    varejo = (await client.post(MOD_CLI, json={"nome": "Varejo"})).json()["id"]
    atacado = (await client.post(MOD_CLI, json={"nome": "Atacado"})).json()["id"]
    do_forn = (await client.post(MOD_FORN, json={"nome": "Serviço"})).json()["id"]

    # Incluir com o modelo: a resposta e o GET trazem o nome.
    r = await client.post(CLI, json={"nome": "Shopee", "modelo_id": varejo})
    assert r.status_code == 201, r.text
    assert (r.json()["modelo_id"], r.json()["modelo_nome"]) == (varejo, "Varejo")
    shopee = r.json()["id"]
    r = await client.post(CLI, json={"nome": "Amazon"})  # sem modelo
    assert r.status_code == 201 and (r.json()["modelo_id"], r.json()["modelo_nome"]) == (None, None)
    amazon = r.json()["id"]
    lista = {a["nome"]: (a["modelo_id"], a["modelo_nome"]) for a in (await client.get(CLI)).json()}
    assert lista == {"amazon": (None, None), "shopee": (varejo, "Varejo")}

    # Modelo que não existe: 422 "Modelo não encontrado." (nada gravado). M-1100: o do "outro
    # papel" vale (o modelo não tem papel).
    for modelo in (str(uuid4()),):
        r = await client.post(CLI, json={"nome": "Magalu", "modelo_id": modelo})
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == {
            "code": "modelo_nao_encontrado",
            "mensagem": "Categoria de parceiro não encontrada.",  # M-1117
        }
        r = await client.patch(f"{CLI}/{amazon}", json={"modelo_id": modelo})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "modelo_nao_encontrado"
    r = await client.post(FORN, json={"nome": "Hero", "modelo_id": varejo})
    assert r.status_code == 201 and r.json()["modelo_nome"] == "Varejo", r.text
    hero = r.json()["id"]
    r = await client.post(CLI, json={"nome": "Magalu", "modelo_id": do_forn})
    assert r.status_code == 201 and r.json()["modelo_nome"] == "Serviço", r.text
    assert (await client.delete(f"{CLI}/{r.json()['id']}")).status_code == 204
    assert (await client.delete(f"{FORN}/{hero}")).status_code == 204
    assert {a["nome"] for a in (await client.get(CLI)).json()} == {"amazon", "shopee"}

    # PATCH: troca o modelo; sem modelo_id no corpo não mexe nele; null (ou "") tira.
    r = await client.patch(f"{CLI}/{shopee}", json={"modelo_id": atacado})
    assert r.status_code == 200 and r.json()["modelo_nome"] == "Atacado"
    r = await client.patch(f"{CLI}/{shopee}", json={"contato": "Ana"})
    assert r.status_code == 200 and r.json()["modelo_nome"] == "Atacado"
    r = await client.patch(f"{CLI}/{shopee}", json={"modelo_id": None})
    assert r.status_code == 200 and (r.json()["modelo_id"], r.json()["modelo_nome"]) == (None, None)
    r = await client.patch(f"{CLI}/{amazon}", json={"modelo_id": varejo})
    assert r.json()["modelo_nome"] == "Varejo"
    r = await client.patch(f"{CLI}/{amazon}", json={"modelo_id": ""})
    assert r.status_code == 200 and r.json()["modelo_id"] is None
    await db.commit()
    gravado = await db.scalar(
        select(FinanceiroAgente.modelo_id).where(FinanceiroAgente.id == UUID(amazon))
    )
    assert gravado is None

    # O nome do modelo trocado aparece na lista do cadastro.
    await client.patch(f"{CLI}/{shopee}", json={"modelo_id": varejo})
    await client.patch(f"{MOD_CLI}/{varejo}", json={"nome": "Varejo online"})
    lista = {a["nome"]: a["modelo_nome"] for a in (await client.get(CLI)).json()}
    assert lista == {"amazon": None, "shopee": "Varejo online"}


async def test_excluir_um_e_a_lixeira(client, make_user, auth_as):
    await _admin(make_user, auth_as)
    usado = (await client.post(MOD_CLI, json={"nome": "Varejo"})).json()["id"]
    livre = (await client.post(MOD_CLI, json={"nome": "Atacado"})).json()["id"]
    sobra = (await client.post(MOD_CLI, json={"nome": "Outro"})).json()["id"]
    for nome in ("A", "B", "C"):
        await client.post(CLI, json={"nome": nome, "modelo_id": usado})
    forn_usado = (await client.post(MOD_FORN, json={"nome": "Serviço"})).json()["id"]
    await client.post(FORN, json={"nome": "Hero", "modelo_id": forn_usado})

    lista = {m["nome"]: m["usos"] for m in (await client.get(MOD_CLI)).json()}
    # M-1100: a lista é uma só (o "Serviço" do fornecedor aparece também).
    assert lista == {"Atacado": 0, "Outro": 0, "Serviço": 1, "Varejo": 3}

    # Um: o usado é recusado com o motivo; o livre sai de vez. M-1100: conta os parceiros.
    r = await client.delete(f"{MOD_CLI}/{usado}")
    assert r.status_code == 409
    assert r.json()["detail"] == {"code": "modelo_em_uso", "mensagem": "Em uso em 3 parceiros."}
    r = await client.delete(f"{MOD_FORN}/{forn_usado}")
    assert r.status_code == 409 and r.json()["detail"]["mensagem"] == "Em uso em 1 parceiro."
    assert (await client.delete(f"{MOD_CLI}/{sobra}")).status_code == 204
    assert (await client.delete(f"{MOD_CLI}/{sobra}")).status_code == 404

    # A janela da lixeira mostra antes o uso de cada um (só confere: nada sai).
    r = await client.post(
        f"{MOD_CLI}/excluir-varios", json={"ids": [usado, livre], "so_conferir": True}
    )
    assert r.status_code == 200, r.text
    assert r.json()["detalhes"] == {usado: "em uso em 3 parceiros", livre: "sem uso"}
    assert len((await client.get(MOD_CLI)).json()) == 3

    # A lixeira: um em uso e um livre = 1 excluído e 1 recusado com o motivo.
    r = await client.post(f"{MOD_CLI}/excluir-varios", json={"ids": [usado, livre]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [livre]
    assert corpo["recusados"] == [
        {"id": usado, "nome": "Varejo", "motivo": "Em uso em 3 parceiros."}
    ]
    assert [m["nome"] for m in (await client.get(MOD_CLI)).json()] == ["Serviço", "Varejo"]
    # O modelo usado (de qualquer papel) não sai pela lixeira.
    r = await client.post(f"{MOD_CLI}/excluir-varios", json={"ids": [forn_usado]})
    assert r.json()["excluidos"] == [] and r.json()["recusados"][0]["motivo"] == (
        "Em uso em 1 parceiro."
    )


async def test_so_administrador(client, make_user, auth_as):
    tudo = {"view": True, "edit": True, "delete": True}
    reqs = (
        ("GET", MOD_CLI, None),
        ("GET", MOD_FORN, None),
        ("POST", MOD_CLI, {"nome": "Z"}),
        ("POST", MOD_FORN, {"nome": "Z"}),
        ("PATCH", f"{MOD_FORN}/{uuid4()}", {"nome": "Z"}),
        ("DELETE", f"{MOD_CLI}/{uuid4()}", None),
        ("POST", f"{MOD_FORN}/excluir-varios", {"ids": [str(uuid4())]}),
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
    assert (await client.get(MOD_CLI)).status_code == 200
    assert (await client.get("/api/financeiro/agente-modelos/outro")).status_code == 422


async def test_historico_e_gerentao(client, db, make_user):
    assert nomes.tela_da_api(MOD_CLI) == "Cadastros › Financeiro › Cliente modelo"
    assert nomes.tela_da_api(f"{MOD_FORN}/excluir-varios") == (
        "Cadastros › Financeiro › Fornecedor modelo"
    )
    # Os de antes continuam.
    assert nomes.tela_da_api(CLI) == "Cadastros › Financeiro › Cliente"
    assert nomes.tela_da_pagina("/cadastros/financeiro-cliente-modelo") == (
        "Cadastros › Financeiro › Cliente modelo"
    )
    assert nomes.tela_da_pagina("/cadastros/financeiro-fornecedor-modelo") == (
        "Cadastros › Financeiro › Fornecedor modelo"
    )
    assert nomes.tela_da_pagina("/cadastros/financeiro-cliente") == (
        "Cadastros › Financeiro › Cliente"
    )
    # M-1100: a tabela virou o Parceiro modelo. M-1117: a categoria de parceiro (o campo do
    # parceiro se chama Categoria).
    assert nomes.TABELAS["financeiro_agente_modelos"] == (
        "Categoria de parceiro (Cadastros › Financeiro)"
    )
    assert nomes.nome_campo("modelo_id", "financeiro_agentes") == "Categoria"
    assert not historico_sql.EXCLUIDAS.search("financeiro_agente_modelos")

    # As rotas que apagam têm o aviso do Gerentão.
    for rota in (
        "DELETE /api/financeiro/agente-modelos/{papel}/{modelo_id}",
        "POST /api/financeiro/agente-modelos/{papel}/excluir-varios",
    ):
        assert gerente_rotas.CUIDADOS[rota][0] == "apaga"

    # O gatilho grava quem criou o modelo e quem o escolheu no cliente (com o login de verdade:
    # é ele que marca a pessoa na transação).
    await db.execute(delete(HistoricoEvento))
    await db.commit()
    eu = await make_user(role=UserRole.ADMIN)
    token, _exp, _jti = issue_session_token(sub=eu.open_id, role=eu.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    r = await client.post(MOD_CLI, json={"nome": "Varejo"})
    assert r.status_code == 201, r.text
    modelo = r.json()["id"]
    r = await client.post(CLI, json={"nome": "Shopee", "modelo_id": modelo})
    assert r.status_code == 201, r.text
    await db.commit()
    gravadas = (
        await db.execute(
            select(
                HistoricoAlteracao.tabela,
                HistoricoAlteracao.operacao,
                HistoricoAlteracao.depois,
                HistoricoAlteracao.ator_id,
            ).order_by(HistoricoAlteracao.id)
        )
    ).all()
    do_modelo = [g for g in gravadas if g[0] == "financeiro_agente_modelos"]
    assert [(g[1], g[2]["nome"], str(g[3])) for g in do_modelo] == [("I", "Varejo", str(eu.id))]
    do_cliente = [g for g in gravadas if g[0] == "financeiro_agentes"]
    assert [(g[1], g[2]["modelo_id"]) for g in do_cliente] == [("I", modelo)]
