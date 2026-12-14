"""M-720 (10/12/2026, Prévia 133): Cadastros › Marketing › Redes sociais — o cadastro das redes, e
as colunas da "Marcas x redes sociais" (/api/redes-sociais/grid) passam a seguir esse cadastro.

Cobre:
- a migration 0610 (num schema rascunho, carregada direto do arquivo, como em
  test_precos_tarefas_migration.py): cria a tabela igual ao model, com as 6 de hoje na ordem e com
  os nomes de hoje, e o downgrade apaga;
- as rotas /api/redes-sociais-cadastro (prefixo próprio): listar, incluir (fim da ordem, código =
  slug sem colidir, religar a desligada), renomear (o código nunca muda: "X (Twitter)" fica
  `twitter`), excluir só DESLIGA e a janela mostra a contagem de contas; 403 sem `redes_sociais`;
- nenhum UPDATE nem DELETE em `redes_sociais` ao renomear ou excluir (o SQL é capturado);
- a grade: colunas na ordem do cadastro, nome do cadastro, rede nova vira coluna, desligada com
  conta fica marcada; sem linhas (ou sem a tabela: código antes do alembic), as 6 de hoje;
- (a) a coluna da rede da conta aceita o código novo e a rede nova não quebra nem entra nos robôs
  (postagem, tokens, Shopee Vídeo, Atendimento);
- (b) a rede desligada não some do robô de postagem para as contas que já existem;
- o nome no Histórico ("Cadastros › Marketing › Redes sociais", nunca o nome de antes da M-719).

A tabela nova não está no `_wipe` do conftest (arquivo de outros): a fixture daqui limpa.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import event, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.historico import nomes
from app.models import REDES_SOCIAIS_PLATAFORMAS, Base, Marca, RedeSocial, RedeSocialToken, UserRole
from app.models.rede_social_cadastro import RedeSocialCadastro
from app.schemas.segments import _slugify
from app.services import redes_sociais_cadastro as svc
from app.services.atendimento import redes as atendimento_redes
from app.services.marketing import autopostagem, postagens

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0610_redes_sociais_cadastro.py"
TABELA = "redes_sociais_cadastro"
ROTA = "/api/redes-sociais-cadastro"
NOME_HISTORICO = "Cadastros › Marketing › Redes sociais"
SEIS = [
    ("instagram", "Instagram"),
    ("facebook", "Facebook"),
    ("twitter", "X (Twitter)"),
    ("tiktok", "TikTok"),
    ("youtube", "YouTube"),
    ("shopee", "Shopee Vídeo"),
]


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0609b_m720", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest_asyncio.fixture(autouse=True)
async def _limpa_cadastro(db: AsyncSession):
    await db.execute(text(f"DELETE FROM {TABELA}"))
    await db.commit()
    yield
    await db.execute(text(f"DELETE FROM {TABELA}"))
    await db.commit()


async def _semear_seis(db: AsyncSession) -> None:
    for ordem, (codigo, nome) in enumerate(SEIS, start=1):
        db.add(RedeSocialCadastro(codigo=codigo, nome=nome, ordem=ordem, ativo=True))
    await db.commit()


async def _marca(db: AsyncSession, nome: str = "Charlots") -> Marca:
    m = Marca(nome=nome, slug=_slugify(nome))
    db.add(m)
    await db.commit()
    await db.refresh(m)
    return m


async def _conta(db: AsyncSession, marca: Marca, plataforma: str, conta: str, **kw) -> RedeSocial:
    r = RedeSocial(marca_id=marca.id, plataforma=plataforma, conta=conta, **kw)
    db.add(r)
    await db.commit()
    await db.refresh(r)
    return r


def _perms(*, view: bool = True, edit: bool = True, delete: bool = True) -> dict:
    return {"redes_sociais": {"view": view, "edit": edit, "delete": delete}}


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _id_de(db: AsyncSession, codigo: str) -> str:
    return str(
        (
            await db.execute(
                select(RedeSocialCadastro.id).where(RedeSocialCadastro.codigo == codigo)
            )
        ).scalar_one()
    )


async def _cadastro(db: AsyncSession) -> list[tuple]:
    """As linhas do cadastro como estão no banco (SQL puro: sem expirar a sessão do teste, cujo
    usuário a autenticação de mentira devolve às rotas)."""
    linhas = (
        await db.execute(
            text(f"SELECT codigo, nome, ordem, ativo FROM {TABELA} ORDER BY ordem, codigo")
        )
    ).all()
    return [tuple(r) for r in linhas]


async def _foto_contas(db: AsyncSession) -> list[tuple]:
    """As contas das marcas como estão (para provar que nada mudou)."""
    linhas = (
        await db.execute(
            text(
                "SELECT id, marca_id, plataforma, conta, ativo, postagem_auto, "
                "postagem_hora_inicio, adspower_user_id, updated_at FROM redes_sociais ORDER BY id"
            )
        )
    ).all()
    return [tuple(r) for r in linhas]


class _Capturador:
    """Guarda o SQL que vai ao banco pelo engine das rotas (o de teste)."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._ouvir)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._ouvir)

    def _ouvir(self, conn, cursor, statement, parameters, context, executemany):
        self.sql.append(statement)

    def mexeu_nas_contas(self) -> list[str]:
        alvo = re.compile(
            r"^\s*(UPDATE|DELETE\s+FROM)\s+(\"?[\w]+\"?\.)?\"?redes_sociais\"?(?![_\w])", re.I
        )
        return [s for s in self.sql if alvo.search(s)]


# ============================================================== migration 0610


def test_0605b_encadeamento_e_as_seis_de_hoje():
    mod = _carregar()
    assert mod.revision == "0610_redes_sociais_cadastro"
    assert mod.down_revision == "0609_pricing_tarefas_marketing"
    # As 6 da migration = as do service = a ordem e os nomes da tela de hoje.
    assert list(mod.REDES) == SEIS
    assert list(svc.REDES_PADRAO) == SEIS
    # Os códigos = os valores do enum de hoje (o que `redes_sociais.plataforma` já guarda).
    assert [c for c, _ in SEIS] == list(REDES_SOCIAIS_PLATAFORMAS)
    # Só cria e insere: nenhuma linha da migration toca `redes_sociais`.
    fonte = _MIGRATION.read_text(encoding="utf-8")
    codigo = fonte.split('"""', 2)[2]  # sem o docstring (que explica o que NÃO faz)
    codigo = "\n".join(linha.split("#")[0] for linha in codigo.splitlines())
    assert not re.search(r"\bUPDATE\b|\bDELETE\b|op\.execute|redes_sociais\b(?!_)", codigo)
    assert 'TABELA = "redes_sociais_cadastro"' in fonte


async def _catalogo(db: AsyncSession, schema: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default, "
                "character_maximum_length FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = :t ORDER BY column_name"
            ),
            {"s": schema, "t": TABELA},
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
            {"s": schema, "t": TABELA},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = :t ORDER BY indexname"
            ),
            {"s": schema, "t": TABELA},
        )
    ).all()
    return {
        "colunas": [(r[0], r[1], r[2], limpo(r[3]), r[4]) for r in colunas],
        "constraints": [(r[0], r[1], limpo(r[2])) for r in constraints],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


@pytest.mark.asyncio
async def test_0605b_cria_igual_ao_model_com_as_seis_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0610"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    mod.SCHEMA = rascunho
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()

        da_migration = await _catalogo(db, rascunho)
        assert da_migration["colunas"], "a migration não criou a tabela"
        do_model = await _catalogo(db, modelo)
        # M-855 (13/12/2026): as 3 colunas do símbolo vêm da 0639 (test_atendimento_servidor_m855.py).
        do_model["colunas"] = [c for c in do_model["colunas"] if not c[0].startswith("simbolo")]
        assert da_migration == do_model
        nomes_ck = {c[0] for c in da_migration["constraints"]}
        assert {
            "ck_redes_sociais_cadastro_codigo_formato",
            "ck_redes_sociais_cadastro_nome_preenchido",
            "pk_redes_sociais_cadastro",
            "uq_redes_sociais_cadastro_codigo",
        } <= nomes_ck

        linhas = (
            await db.execute(
                text(f'SELECT codigo, nome, ordem, ativo FROM "{rascunho}".{TABELA} ORDER BY ordem')
            )
        ).all()
        assert [tuple(r) for r in linhas] == [
            (c, n, i, True) for i, (c, n) in enumerate(SEIS, start=1)
        ]
        # O CHECK do código: maiúscula, espaço e comprido demais não entram.
        for ruim in ("Kwai", "rede nova", "x" * 33):
            with pytest.raises(Exception):  # noqa: B017, PT011
                async with db.begin_nested():
                    await db.execute(
                        text(
                            f'INSERT INTO "{rascunho}".{TABELA} (codigo, nome, ordem) '
                            "VALUES (:c, 'X', 9)"
                        ),
                        {"c": ruim},
                    )
        await db.rollback()

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        existe = (
            await db.execute(text("SELECT to_regclass(:t)"), {"t": f'"{rascunho}".{TABELA}'})
        ).scalar_one()
        assert existe is None
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ============================================================== rotas do cadastro


@pytest.mark.asyncio
async def test_m720_sem_redes_sociais_da_403(client, db, make_user, auth_as):
    await _semear_seis(db)
    rid = await _id_de(db, "twitter")
    sem = await make_user(permissions={"marcas": {"view": True, "edit": True, "delete": True}})
    auth_as(sem)
    assert (await client.get(ROTA)).status_code == 403
    assert (await client.get("/api/redes-sociais/grid")).status_code == 403
    assert (await client.post(ROTA, json={"nome": "Kwai"})).status_code == 403
    assert (await client.patch(f"{ROTA}/{rid}", json={"nome": "X"})).status_code == 403
    assert (await client.delete(f"{ROTA}/{rid}")).status_code == 403
    assert (
        await client.post(f"{ROTA}/excluir-varios", json={"ids": [rid], "so_conferir": True})
    ).status_code == 403

    # Só ver: lê, mas não inclui, renomeia nem exclui.
    so_ver = await make_user(permissions=_perms(edit=False, delete=False))
    auth_as(so_ver)
    assert (await client.get(ROTA)).status_code == 200
    assert (await client.post(ROTA, json={"nome": "Kwai"})).status_code == 403
    assert (await client.patch(f"{ROTA}/{rid}", json={"nome": "X"})).status_code == 403
    assert (await client.delete(f"{ROTA}/{rid}")).status_code == 403
    assert (await client.post(f"{ROTA}/excluir-varios", json={"ids": [rid]})).status_code == 403
    # Nada mudou.
    assert await _cadastro(db) == [(c, n, i, True) for i, (c, n) in enumerate(SEIS, start=1)]


@pytest.mark.asyncio
async def test_m720_lista_incluir_no_fim_e_codigo_sem_colidir(client, db, make_user, auth_as):
    await _semear_seis(db)
    marca = await _marca(db)
    await _conta(db, marca, "instagram", "charlots")
    await _conta(db, marca, "instagram", "charlots.loja")
    auth_as(await make_user(permissions=_perms(delete=False)))

    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    lista = r.json()
    assert [(x["codigo"], x["nome"], x["ordem"]) for x in lista] == [
        (c, n, i) for i, (c, n) in enumerate(SEIS, start=1)
    ]
    assert lista[0]["contas"] == 2 and all(x["conecta"] for x in lista)

    r = await client.post(ROTA, json={"nome": "  Kwai  "})
    assert r.status_code == 201, r.text
    kwai = r.json()
    assert (kwai["codigo"], kwai["nome"], kwai["ordem"], kwai["ativo"]) == ("kwai", "Kwai", 7, True)
    assert kwai["conecta"] is False and kwai["religada"] is False

    # Mesmo nome (sem diferença de maiúscula/espaço): 409 com a frase.
    r = await client.post(ROTA, json={"nome": "KWAI"})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "rede_ja_existe"
    # Nome cujo slug colide com uma rede ligada de outro nome: código com sufixo.
    r = await client.post(ROTA, json={"nome": "Instagram!"})
    assert r.status_code == 201, r.text
    assert (r.json()["codigo"], r.json()["ordem"]) == ("instagram_2", 8)
    # Vazio, comprido demais e sem letra: 422 com a frase.
    for nome, code in (("   ", "nome_vazio"), ("x" * 61, "nome_longo"), ("!!!", "nome_sem_letra")):
        r = await client.post(ROTA, json={"nome": nome})
        assert r.status_code == 422, (nome, r.text)
        assert r.json()["detail"]["code"] == code
        assert r.json()["detail"]["mensagem"]


@pytest.mark.asyncio
async def test_m720_renomear_x_twitter_mantem_o_codigo_e_as_contas(client, db, make_user, auth_as):
    await _semear_seis(db)
    marca = await _marca(db)
    conta = await _conta(db, marca, "twitter", "charlots_x")
    await _admin(make_user, auth_as)
    antes = await _foto_contas(db)
    rid = await _id_de(db, "twitter")

    with _Capturador() as cap:
        r = await client.patch(f"{ROTA}/{rid}", json={"nome": "X"})
    assert r.status_code == 200, r.text
    assert (r.json()["codigo"], r.json()["nome"], r.json()["contas"]) == ("twitter", "X", 1)
    assert cap.mexeu_nas_contas() == []
    assert any(re.match(r"^\s*UPDATE", s, re.I) and TABELA in s for s in cap.sql), (
        "o capturador viu o UPDATE do nome"
    )
    assert await _foto_contas(db) == antes

    # A grade: a coluna `twitter` com o nome novo, a conta no mesmo lugar.
    g = (await client.get("/api/redes-sociais/grid")).json()
    assert g["plataformas"] == [c for c, _ in SEIS]
    assert {x["codigo"]: x["nome"] for x in g["redes"]}["twitter"] == "X"
    linha = next(x for x in g["rows"] if x["marca"]["id"] == str(marca.id))
    assert [c["id"] for c in linha["cells"]["twitter"]] == [str(conta.id)]

    # Renomear para o nome de outra ligada: 409.
    r = await client.patch(f"{ROTA}/{rid}", json={"nome": "tiktok"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "rede_ja_existe"


@pytest.mark.asyncio
async def test_m720_excluir_avisa_a_contagem_e_so_desliga(client, db, make_user, auth_as):
    await _semear_seis(db)
    marca = await _marca(db)
    outra = await _marca(db, "Uranyx")
    await _conta(db, marca, "youtube", "charlots")
    await _conta(db, outra, "youtube", "uranyx")
    await _conta(db, marca, "facebook", "charlots")
    await _admin(make_user, auth_as)
    yt, fb, tk = [await _id_de(db, c) for c in ("youtube", "facebook", "tiktok")]
    antes = await _foto_contas(db)

    # A janela (só conferir): a contagem de cada uma; nada muda.
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [yt, fb, tk], "so_conferir": True})
    assert r.status_code == 200, r.text
    detalhes = r.json()["detalhes"]
    assert detalhes[yt] == "2 contas usam esta rede; ela será desligada, nada é apagado"
    assert detalhes[fb] == "1 conta usa esta rede; ela será desligada, nada é apagado"
    assert detalhes[tk] == "Nenhuma conta usa esta rede; ela será desligada, nada é apagado"
    assert all(r[3] for r in await _cadastro(db))

    with _Capturador() as cap:
        r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [yt, fb]})
        assert r.status_code == 200, r.text
        assert sorted(r.json()["excluidos"]) == sorted([yt, fb])
        r = await client.delete(f"{ROTA}/{tk}")
        assert r.status_code == 204
        # De novo: já estava desligada (nota, não erro).
        r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [tk]})
        assert r.status_code == 200
        assert r.json()["notas"][0]["motivo"] == "já estava desligada"
    assert cap.mexeu_nas_contas() == []
    assert not any(re.match(r"^\s*DELETE", s, re.I) and TABELA in s for s in cap.sql)
    # Nenhuma linha do cadastro saiu; as 3 desligadas; as contas iguais.
    assert {r[0]: r[3] for r in await _cadastro(db)} == {
        "instagram": True,
        "facebook": False,
        "twitter": True,
        "tiktok": False,
        "youtube": False,
        "shopee": True,
    }
    assert await _foto_contas(db) == antes

    # A lista do cadastro: só as ligadas. A grade: as ligadas + as desligadas COM conta, marcadas.
    assert [x["codigo"] for x in (await client.get(ROTA)).json()] == [
        "instagram",
        "twitter",
        "shopee",
    ]
    g = (await client.get("/api/redes-sociais/grid")).json()
    assert g["plataformas"] == ["instagram", "facebook", "twitter", "youtube", "shopee"]
    assert {x["codigo"]: x["ativo"] for x in g["redes"]} == {
        "instagram": True,
        "facebook": False,
        "twitter": True,
        "youtube": False,
        "shopee": True,
    }

    # Incluir de novo o nome da desligada: religa, com o código e as contas de antes.
    r = await client.post(ROTA, json={"nome": "YouTube"})
    assert r.status_code == 201, r.text
    assert (r.json()["codigo"], r.json()["religada"], r.json()["contas"]) == ("youtube", True, 2)
    # E o nome cujo slug é o código de uma desligada também ("Facebook." → facebook).
    r = await client.post(ROTA, json={"nome": "Facebook."})
    assert r.status_code == 201, r.text
    assert (r.json()["codigo"], r.json()["nome"], r.json()["religada"]) == (
        "facebook",
        "Facebook.",
        True,
    )
    assert await _foto_contas(db) == antes


# ============================================================== a grade segue o cadastro


@pytest.mark.asyncio
async def test_m720_grade_sem_cadastro_e_sem_tabela_usa_as_seis(
    client, db, make_user, auth_as, monkeypatch
):
    """Sem linhas (banco de teste, como os testes de antes) ou sem a tabela (o código no ar antes
    do alembic): as 6 de hoje; conta só nas 6."""
    marca = await _marca(db)
    await _admin(make_user, auth_as)
    g = (await client.get("/api/redes-sociais/grid")).json()
    assert g["plataformas"] == [c for c, _ in SEIS]
    assert [(x["codigo"], x["nome"], x["ativo"], x["conecta"]) for x in g["redes"]] == [
        (c, n, True, True) for c, n in SEIS
    ]
    r = await client.post(
        "/api/redes-sociais", json={"marca_id": str(marca.id), "plataforma": "kwai", "conta": "x"}
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "rede_social_desconhecida"

    # A tabela "não existe" (42P01): a rota não dá 500 e a transação segue (SAVEPOINT).
    class _CausaError(Exception):
        sqlstate = "42P01"

    orig = Exception("relation redes_sociais_cadastro does not exist")
    orig.__cause__ = _CausaError()

    async def _sem_tabela(session):
        await session.execute(text("SELECT 1"))
        raise ProgrammingError("SELECT … FROM redes_sociais_cadastro", {}, orig)

    monkeypatch.setattr(svc, "_TABELA_OK", False)
    monkeypatch.setattr(svc, "todas", _sem_tabela)
    g = (await client.get("/api/redes-sociais/grid")).json()
    assert g["plataformas"] == [c for c, _ in SEIS]
    r = await client.post(
        "/api/redes-sociais",
        json={"marca_id": str(marca.id), "plataforma": "tiktok", "conta": "charlots"},
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        "/api/redes-sociais", json={"marca_id": str(marca.id), "plataforma": "kwai", "conta": "x"}
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_m720_grade_na_ordem_do_cadastro_e_rede_nova_vira_coluna(
    client, db, make_user, auth_as
):
    await _semear_seis(db)
    await _marca(db)
    await _admin(make_user, auth_as)
    assert (await client.post(ROTA, json={"nome": "Kwai"})).status_code == 201
    g = (await client.get("/api/redes-sociais/grid")).json()
    assert g["plataformas"] == [*(c for c, _ in SEIS), "kwai"]
    assert g["redes"][-1] == {"codigo": "kwai", "nome": "Kwai", "ativo": True, "conecta": False}
    assert all(set(x["cells"]) == set(g["plataformas"]) for x in g["rows"])
    # Rede nova desligada SEM conta some da grade.
    await client.delete(f"{ROTA}/{await _id_de(db, 'kwai')}")
    g = (await client.get("/api/redes-sociais/grid")).json()
    assert "kwai" not in g["plataformas"]


# ================================================ (a) rede nova: aceita e fica fora dos robôs


@pytest.mark.asyncio
async def test_m720_a_rede_nova_aceita_a_conta_e_nao_entra_nos_robos(
    client, db, make_user, auth_as
):
    await _semear_seis(db)
    marca = await _marca(db, "Charlots")  # uma das marcas do Atendimento (MARCAS_REDES)
    await _admin(make_user, auth_as)
    assert (await client.post(ROTA, json={"nome": "Kwai"})).status_code == 201

    # A coluna que guarda a rede da conta (String(32), sem CHECK de lista) aceita o código novo.
    r = await client.post(
        "/api/redes-sociais",
        json={"marca_id": str(marca.id), "plataforma": "kwai", "conta": "@charlots_kwai"},
    )
    assert r.status_code == 201, r.text
    nova = r.json()
    assert (nova["plataforma"], nova["conta"], nova["postagem_auto"]) == (
        "kwai",
        "charlots_kwai",
        False,
    )
    ig = (
        await client.post(
            "/api/redes-sociais",
            json={"marca_id": str(marca.id), "plataforma": "instagram", "conta": "charlots"},
        )
    ).json()
    # Código desconhecido: 422 com a frase (não 500).
    r = await client.post(
        "/api/redes-sociais",
        json={"marca_id": str(marca.id), "plataforma": "orkut", "conta": "x"},
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "rede_social_desconhecida"

    # A grade mostra a conta na coluna nova (conecta = falso).
    g = (await client.get("/api/redes-sociais/grid")).json()
    linha = next(x for x in g["rows"] if x["marca"]["id"] == str(marca.id))
    assert [c["conta"] for c in linha["cells"]["kwai"]] == ["charlots_kwai"]

    # Não publica: publicação automática e AdsPower recusados (422 com a frase), no POST e no PATCH.
    r = await client.post(
        "/api/redes-sociais",
        json={
            "marca_id": str(marca.id),
            "plataforma": "kwai",
            "conta": "outra",
            "adspower_user_id": "k1",
        },
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "rede_nova_nao_publica"
    for corpo in ({"postagem_auto": True}, {"adspower_user_id": "k1"}):
        r = await client.patch(f"/api/redes-sociais/{nova['id']}", json=corpo)
        assert r.status_code == 422, corpo
        assert r.json()["detail"]["code"] == "rede_nova_nao_publica"
        assert "não publica" in r.json()["detail"]["mensagem"]
    # Editar o resto vale (e mandar o interruptor desligado também, como a tela manda).
    r = await client.patch(
        f"/api/redes-sociais/{nova['id']}",
        json={
            "obs": "só cadastro",
            "postagem_auto": False,
            "adspower_user_id": None,
            "postagem_hora_inicio": 9,
        },
    )
    assert r.status_code == 200, r.text
    # Trocar a conta do Instagram (com publicação automática) para a rede nova: recusado.
    await client.patch(
        f"/api/redes-sociais/{ig['id']}", json={"postagem_auto": True, "postagem_hora_inicio": 8}
    )
    r = await client.patch(f"/api/redes-sociais/{ig['id']}", json={"plataforma": "kwai"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "rede_nova_nao_publica"

    # Não conecta: nem token colado (Meta) nem autorização da Shopee.
    r = await client.post(
        f"/api/redes-sociais/{nova['id']}/conectar",
        json={"access_token": "token-falso-de-teste-m720-xyz"},
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "rede_nova_nao_conecta"
    r = await client.post(
        f"/api/redes-sociais/{nova['id']}/shopee/iniciar",
        json={"partner_id": 1, "partner_key": "chave-falsa-teste"},
    )
    assert r.status_code == 422
    tokens = (
        (
            await db.execute(
                select(RedeSocialToken).where(RedeSocialToken.rede_social_id == nova["id"])
            )
        )
        .scalars()
        .all()
    )
    assert tokens == []  # sem token: o alerta de token vencendo e a renovação da Shopee não a veem

    # Robô de postagem: fora da fila da marca e, mesmo forçada no banco, "plataforma não suportada".
    conta_kwai = await db.get(RedeSocial, nova["id"])
    fila = await autopostagem.contas_da_fila(db, marca.id)
    assert "kwai" not in {c.plataforma for c in fila}
    await db.execute(
        text(
            "UPDATE redes_sociais SET postagem_auto = true, postagem_hora_inicio = 8 WHERE id = :i"
        ),
        {"i": nova["id"]},
    )
    await db.commit()
    await db.refresh(conta_kwai)
    assert (
        postagens.motivo_da_conta(conta_kwai, None, automatico=True) == "plataforma_nao_suportada"
    )
    assert postagens.motivo_da_conta(conta_kwai, None) == "plataforma_nao_suportada"
    assert "kwai" not in postagens.PLATAFORMAS_SUPORTADAS

    # Atendimento: só Instagram e Facebook das marcas dele.
    contas_atend = await atendimento_redes.contas_das_marcas(db)
    assert {c.plataforma for c in contas_atend} == {"instagram"}


# ============================================================== (b) desligada continua no robô


@pytest.mark.asyncio
async def test_m720_b_rede_desligada_nao_some_do_robo(client, db, make_user, auth_as):
    await _semear_seis(db)
    marca = await _marca(db, "Charlots")
    ig = await _conta(
        db, marca, "instagram", "charlots", postagem_auto=True, postagem_hora_inicio=8
    )
    tk = await _conta(
        db,
        marca,
        "tiktok",
        "charlots_tt",
        postagem_auto=True,
        postagem_hora_inicio=9,
        adspower_user_id="k9",
    )
    await _admin(make_user, auth_as)
    antes = await _foto_contas(db)
    ligadas_antes = {c.id for c in await autopostagem.contas_ligadas(db)}
    assert ligadas_antes == {ig.id, tk.id}

    ids = [await _id_de(db, "instagram"), await _id_de(db, "tiktok")]
    with _Capturador() as cap:
        r = await client.post(f"{ROTA}/excluir-varios", json={"ids": ids})
    assert r.status_code == 200, r.text
    assert cap.mexeu_nas_contas() == []
    assert await _foto_contas(db) == antes

    # O robô continua: as mesmas contas ligadas, na fila e sem motivo de plataforma.
    assert {c.id for c in await autopostagem.contas_ligadas(db)} == ligadas_antes
    assert {c.id for c in await autopostagem.contas_da_fila(db, marca.id)} == ligadas_antes
    for conta in (await db.get(RedeSocial, ig.id), await db.get(RedeSocial, tk.id)):
        assert postagens.motivo_da_conta(conta, None, automatico=True) != "plataforma_nao_suportada"
    # E o Atendimento também (o Instagram da marca).
    assert {c.plataforma for c in await atendimento_redes.contas_das_marcas(db)} == {"instagram"}

    # Na grade, as colunas ficam (marcadas desligadas) com as contas.
    g = (await client.get("/api/redes-sociais/grid")).json()
    assert {x["codigo"]: x["ativo"] for x in g["redes"]}["instagram"] is False
    assert g["plataformas"][0] == "instagram"
    # Conta NOVA nelas, não (sumiram do Incluir); a que existe segue editável.
    r = await client.post(
        "/api/redes-sociais",
        json={"marca_id": str(marca.id), "plataforma": "instagram", "conta": "charlots.loja"},
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "rede_social_desligada"
    assert "desligada" in r.json()["detail"]["mensagem"]
    r = await client.patch(
        f"/api/redes-sociais/{ig.id}", json={"obs": "segue", "postagem_max_dia": 3}
    )
    assert r.status_code == 200, r.text
    r = await client.patch(f"/api/redes-sociais/{tk.id}", json={"adspower_user_id": "k10"})
    assert r.status_code == 200, r.text
    # Trocar OUTRA conta para a rede desligada: recusado.
    fb = await _conta(db, marca, "facebook", "charlots")
    r = await client.patch(f"/api/redes-sociais/{fb.id}", json={"plataforma": "instagram"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "rede_social_desligada"


# ============================================================== Histórico


def test_m720_nome_no_historico():
    assert nomes.tela_da_pagina("/cadastros/redes-sociais-cadastro") == NOME_HISTORICO
    for caminho in (ROTA, f"{ROTA}/123", f"{ROTA}/excluir-varios"):
        assert nomes.tela_da_api(caminho) == NOME_HISTORICO, caminho
    # A Marcas x redes sociais (M-719) não muda e não pega o prefixo novo.
    marcas_x_redes = "Cadastros › Marketing › Marcas x redes sociais"
    assert nomes.tela_da_pagina("/cadastros/redes-sociais") == marcas_x_redes
    assert nomes.tela_da_api("/api/redes-sociais/grid") == marcas_x_redes
    # Nunca os nomes de antes da M-719 (eles levam à Marcas x redes sociais no filtro).
    for antes in ("Cadastros › Redes sociais", "Cadastros › Redes Sociais"):
        assert NOME_HISTORICO != antes
        assert nomes.TELAS_RENOMEADAS[antes] == marcas_x_redes
    assert NOME_HISTORICO not in nomes.TELAS_RENOMEADAS
    assert nomes.telas_do_filtro(NOME_HISTORICO) == [NOME_HISTORICO]
    assert nomes.nome_tabela(TABELA) == "Rede social (Cadastros)"


@pytest.mark.asyncio
async def test_m720_revisao_ultima_ligada_nome_sem_latina_e_conflito(
    client, db, make_user, auth_as
):
    """Da revisão adversarial: (a) a última rede ligada não desliga (a grade ficaria sem rede para
    conta nova e o "+ Incluir" mandaria uma rede desligada); (b) nome só com ideogramas = a frase
    certa (o código sai do nome sem acento); (c) o 409 da corrida diz o nome da rede que ficou."""
    await _semear_seis(db)
    await _admin(make_user, auth_as)

    # (b)
    r = await client.post(ROTA, json={"nome": "抖音"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == {"code": "nome_sem_letra", "mensagem": svc.MSG_NOME_SEM_LETRA}
    assert svc.MSG_NOME_SEM_LETRA == "O nome precisa de pelo menos uma letra de a a z ou um número."

    # (c) "Lemon8" gravou; "Lemon8!" ao mesmo tempo dá o mesmo código: a frase diz "Lemon8".
    assert (await client.post(ROTA, json={"nome": "Lemon8"})).status_code == 201
    assert await svc.nome_do_conflito(db, "Lemon8!") == "Lemon8"
    assert await svc.nome_do_conflito(db, "  LEMON8 ") == "Lemon8"
    assert await svc.nome_do_conflito(db, "Instagram") == "Instagram"
    assert await svc.nome_do_conflito(db, "Kwai") == "Kwai", "sem rede igual: o digitado"

    # (a) Desligar todas de uma vez: a última da lista fica, com a frase.
    codigos = [*REDES_SOCIAIS_PLATAFORMAS, "lemon8"]
    ids = [await _id_de(db, c) for c in codigos]
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": ids})
    assert r.status_code == 200, r.text
    assert sorted(r.json()["excluidos"]) == sorted(ids[:-1])
    assert [x["motivo"] for x in r.json()["recusados"]] == [svc.MSG_ULTIMA_LIGADA]
    assert {x[0]: x[3] for x in await _cadastro(db)} == {
        **dict.fromkeys(REDES_SOCIAIS_PLATAFORMAS, False),
        "lemon8": True,
    }
    # Uma a uma também.
    r = await client.delete(f"{ROTA}/{ids[-1]}")
    assert r.status_code == 422
    assert r.json()["detail"] == {"code": "ultima_rede_ligada", "mensagem": svc.MSG_ULTIMA_LIGADA}
    # Com outra ligada de novo, desliga.
    assert (await client.post(ROTA, json={"nome": "Instagram"})).json()["religada"] is True
    assert (await client.delete(f"{ROTA}/{ids[-1]}")).status_code == 204
    g = (await client.get("/api/redes-sociais/grid")).json()
    assert [x["codigo"] for x in g["redes"] if x["ativo"]] == ["instagram"]
