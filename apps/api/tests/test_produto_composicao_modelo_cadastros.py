"""M-208 (01/12/2026): Cadastros › Produtos composição e Produtos modelo.

Cobre:
- migration 0538 num schema de teste: os tipos "Composição" (chave 'composicao') e "Modelo"
  (chave 'modelo'), a coluna `estrutura`, o índice do nome por centro (NULLS NOT DISTINCT) igual ao
  do modelo, a carga dos 8 kits em Celular e dos 16 modelos em Mala (só o que falta, nada mais), e
  o downgrade (volta o índice por tipo) e a subida de novo;
- POST "": centro obrigatório nos dois tipos (as recusas da Categoria), `estrutura` só na
  Composição, nome único por centro (nos tipos de antes, por tipo);
- GET "": centro e estrutura de cada linha, por centro e nome em A–Z com o número na ordem;
- PATCH (lápis): nome e estrutura; o centro fica; entrar nos tipos pelo lápis é recusado;
- só administrador cria, edita e exclui; GET /composicoes, GET /modelos e GET /listas (os menus);
- Cadastros › Centro de custo: composição e modelo contam no uso (o centro não sai).
O ERP é falso (monkeypatch): nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path
from uuid import UUID

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Base, CentroCusto, ProdutoCadastro, ProdutoCadastroTipo, UserRole
from app.models.produto_cadastro import CHAVE_COMPOSICAO, CHAVE_MODELO, CHAVES_POR_CENTRO
from app.services import produto_cadastros as svc
from app.services import produto_composicao as pcomp

pytestmark = pytest.mark.asyncio

CADS = "/api/produto-cadastros"
_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0538_produto_composicao_modelo.py"

# A carga do pedido (item 2), nos nomes e estruturas exatos.
KITS = {
    "Kit 1": "+a001",
    "Kit 2": "+a003",
    "Kit 3": "+a004",
    "Kit 4": "+a003+a004",
    "Kit 5": "+a004+a019",
    "Kit 6": "+a003+a019",
    "Kit 7": "+a020",
    "Kit 8": "+a003+a019+a020",
}
MODELOS = [
    "M1 Listrada",
    "M2 Lisa",
    "M3 Chanfrada",
    "M4 Losangulo",
    "M5 Mista",
    "M6 Sorriso",
    "ME1 Executivo",
    "ME2 Executivo",
    "P1 Brilho Listrada",
    "P2 Arco",
    "P3 Fashion",
    "P4 Escudo",
    "P5 Seta",
    "P6 Minecraft",
    "P7 Onda",
    "P8 Sinal",
]


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0538", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
async def cena(db):
    """Os tipos Categoria, Tag de envio, Cor, Composição e Modelo; os centros Celular, Eletro,
    Insumos e Mala; a Categoria Celular (centro Celular), a tag .sp e a cor Azul."""
    tipos = {
        "categoria": ProdutoCadastroTipo(nome="Categoria", chave="categoria"),
        "tag_envio": ProdutoCadastroTipo(nome="Tag de envio", chave="tag_envio"),
        "cor": ProdutoCadastroTipo(nome="Cor", chave="cor"),
        CHAVE_COMPOSICAO: ProdutoCadastroTipo(nome="Composição", chave=CHAVE_COMPOSICAO),
        CHAVE_MODELO: ProdutoCadastroTipo(nome="Modelo", chave=CHAVE_MODELO),
    }
    centros = {n: CentroCusto(nome=n) for n in ("Celular", "Eletro", "Insumos", "Mala")}
    db.add_all([*tipos.values(), *centros.values()])
    await db.flush()
    celular = ProdutoCadastro(
        tipo_id=tipos["categoria"].id, nome="Celular", centro_custo_id=centros["Celular"].id
    )
    sp = ProdutoCadastro(tipo_id=tipos["tag_envio"].id, nome=".sp")
    azul = ProdutoCadastro(tipo_id=tipos["cor"].id, nome="Azul")
    db.add_all([celular, sp, azul])
    await db.commit()
    return {"tipo": tipos, "cc": centros, "azul": azul, "sp": sp, "celular": celular}


@pytest.fixture
def erp(monkeypatch):
    """ERP falso: nenhuma categoria com produto e nenhum kit (a lixeira da Composição pede os kits
    que a mostram reconhecida pelo código)."""

    async def falso(tags=None, kits=False):
        uso = {"products": 0, "categories": {}, "without_category": 0, "tags": {}}
        return {**uso, "kits": []} if kits else uso

    monkeypatch.setattr(svc, "uso_no_erp", falso)


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _novo(client, cena, chave: str, nome: str, centro: str | None, **extra):
    corpo = {"tipo_id": str(cena["tipo"][chave].id), "nome": nome, **extra}
    if centro is not None:
        corpo["centro_custo_id"] = str(cena["cc"][centro].id)
    return await client.post(CADS, json=corpo)


# ================================================================ migration 0538


async def test_0538_vem_depois_da_0537_e_a_carga_e_a_do_pedido():
    mod = _carregar()
    assert mod.revision == "0538_produto_composicao_modelo"
    assert mod.down_revision == "0537_produto_cadastros_centro_custo"
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    assert len(roteiro.get_heads()) == 1, roteiro.get_heads()
    assert dict(mod.KITS) == KITS
    assert list(mod.MODELOS) == MODELOS
    assert (mod.CENTRO_KITS, mod.CENTRO_MODELOS) == ("Celular", "Mala")
    # As chaves fixas da migration são as do modelo vivo.
    assert (mod.CHAVE_COMPOSICAO, mod.CHAVE_MODELO) == CHAVES_POR_CENTRO
    assert mod.ESTRUTURA_MAX == ProdutoCadastro.__table__.c.estrutura.type.length


async def _catalogo(db: AsyncSession, schema: str) -> dict:
    """A coluna `estrutura` e os índices de `produto_cadastros`."""

    def limpo(s: str | None) -> str | None:
        return s.replace(f'"{schema}".', "").replace(f"{schema}.", "") if s else s

    p = {"s": schema, "t": "produto_cadastros"}
    coluna = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, character_maximum_length, is_nullable, "
                "column_default FROM information_schema.columns WHERE table_schema = :s "
                "AND table_name = :t AND column_name = 'estrutura'"
            ),
            p,
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s "
                "AND tablename = :t ORDER BY indexname"
            ),
            p,
        )
    ).all()
    return {
        "coluna": [tuple(r) for r in coluna],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


async def test_migration_0538_tipos_estrutura_indice_carga_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0538"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # O que a 0538 encontra na produção: produto_cadastros como a 0537 deixou (com o centro, sem a
    # estrutura e com o índice do nome por tipo), os tipos e os centros de custo.
    for t in ("produto_cadastro_tipos", "centros_custo"):
        await db.execute(text(f'CREATE TABLE "{rascunho}".{t} (LIKE "{modelo}".{t} INCLUDING ALL)'))
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".produto_cadastros '
            f'(LIKE "{modelo}".produto_cadastros INCLUDING DEFAULTS INCLUDING CONSTRAINTS)'
        )
    )
    await db.execute(text(f'ALTER TABLE "{rascunho}".produto_cadastros DROP COLUMN estrutura'))
    await db.execute(
        text(
            f'ALTER TABLE "{rascunho}".produto_cadastros ADD CONSTRAINT pk_produto_cadastros '
            "PRIMARY KEY (id)"
        )
    )
    await db.execute(
        text(
            "CREATE UNIQUE INDEX uq_produto_cadastros_tipo_nome ON "
            f'"{rascunho}".produto_cadastros (tipo_id, lower(nome))'
        )
    )
    tipo = {"categoria": uuid.uuid4(), "cor": uuid.uuid4()}
    for chave, tid in tipo.items():
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".produto_cadastro_tipos (id, nome, chave) '
                "VALUES (:id, :nome, :chave)"
            ),
            {"id": tid, "nome": chave.title(), "chave": chave},
        )
    centro = {n: uuid.uuid4() for n in ("Celular", "Eletro", "Insumos", "Mala")}
    for nome, cid in centro.items():
        await db.execute(
            text(f'INSERT INTO "{rascunho}".centros_custo (id, nome) VALUES (:id, :nome)'),
            {"id": cid, "nome": nome},
        )
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".produto_cadastros (tipo_id, nome, centro_custo_id) '
            "VALUES (:cat, 'Celular', :cel), (:cor, 'Azul', NULL)"
        ),
        {"cat": tipo["categoria"], "cel": centro["Celular"], "cor": tipo["cor"]},
    )
    await db.commit()

    def _rodar(conn, passo: str):
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            return getattr(mod, passo)(*((conn,) if passo in ("carga",) else ()))

    async def _cadastros(
        estrutura: bool = True,
    ) -> dict[tuple[str | None, str | None, str], str | None]:
        r = await db.execute(
            text(
                f"SELECT t.chave, cc.nome, c.nome, {'c.estrutura' if estrutura else 'NULL'} FROM "
                f'"{rascunho}".produto_cadastros c '
                f'JOIN "{rascunho}".produto_cadastro_tipos t ON t.id = c.tipo_id '
                f'LEFT JOIN "{rascunho}".centros_custo cc ON cc.id = c.centro_custo_id'
            )
        )
        return {(chave, cc, nome): e for chave, cc, nome, e in r.all()}

    esperado = {
        ("categoria", "Celular", "Celular"): None,
        ("cor", None, "Azul"): None,
        **{("composicao", "Celular", n): e for n, e in KITS.items()},
        **{("modelo", "Mala", n): None for n in MODELOS},
    }
    mod.SCHEMA = rascunho
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        tipos = dict(
            (
                await db.execute(
                    text(f'SELECT chave, nome FROM "{rascunho}".produto_cadastro_tipos')
                )
            ).all()
        )
        assert tipos == {
            "categoria": "Categoria",
            "cor": "Cor",
            "composicao": "Composição",
            "modelo": "Modelo",
        }
        feito = await _catalogo(db, rascunho)
        assert feito["coluna"] == [("estrutura", "varchar", 120, "YES", None)]
        assert (
            "uq_produto_cadastros_tipo_centro_nome",
            "CREATE UNIQUE INDEX uq_produto_cadastros_tipo_centro_nome ON produto_cadastros "
            "USING btree (tipo_id, centro_custo_id, lower((nome)::text)) NULLS NOT DISTINCT",
        ) in feito["indices"]
        assert not any(n == "uq_produto_cadastros_tipo_nome" for n, _ in feito["indices"])
        # Igual ao modelo (models/produto_cadastro.py).
        assert feito == await _catalogo(db, modelo)
        # A carga: os 8 kits em Celular (com a estrutura) e os 16 modelos em Mala; nada mais.
        assert await _cadastros() == esperado

        # Rodar a carga de novo não duplica (nem com outra grafia) e não mexe no que existe.
        await db.execute(
            text(
                f"UPDATE \"{rascunho}\".produto_cadastros SET nome = 'KIT 1', estrutura = NULL "
                "WHERE nome = 'Kit 1'"
            )
        )
        await db.commit()
        conn = await db.connection()
        assert await conn.run_sync(_rodar, "carga") == {"composicao": 0, "modelo": 0}
        await db.commit()
        assert ("composicao", "Celular", "KIT 1") in await _cadastros()
        await db.execute(
            text(
                f"UPDATE \"{rascunho}\".produto_cadastros SET nome = 'Kit 1', estrutura = '+a001' "
                "WHERE nome = 'KIT 1'"
            )
        )
        # Um modelo apagado volta (só ele).
        await db.execute(
            text(f"DELETE FROM \"{rascunho}\".produto_cadastros WHERE nome = 'P8 Sinal'")
        )
        await db.commit()
        conn = await db.connection()
        assert await conn.run_sync(_rodar, "carga") == {"composicao": 0, "modelo": 1}
        await db.commit()
        assert await _cadastros() == esperado

        # O índice: o mesmo nome em outro centro passa; no mesmo centro (sem olhar maiúsculas),
        # não; nos tipos sem centro, o nome segue único no tipo.
        comp = (
            await db.execute(
                text(
                    f'SELECT id FROM "{rascunho}".produto_cadastro_tipos '
                    "WHERE chave = 'composicao'"
                )
            )
        ).scalar_one()
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".produto_cadastros (tipo_id, nome, centro_custo_id) '
                "VALUES (:t, 'Kit 1', :c)"
            ),
            {"t": comp, "c": centro["Eletro"]},
        )
        await db.commit()
        with pytest.raises(IntegrityError, match="uq_produto_cadastros_tipo_centro_nome"):
            await db.execute(
                text(
                    f'INSERT INTO "{rascunho}".produto_cadastros (tipo_id, nome, centro_custo_id) '
                    "VALUES (:t, 'KIT 1', :c)"
                ),
                {"t": comp, "c": centro["Celular"]},
            )
        await db.rollback()
        with pytest.raises(IntegrityError, match="uq_produto_cadastros_tipo_centro_nome"):
            await db.execute(
                text(
                    f'INSERT INTO "{rascunho}".produto_cadastros (tipo_id, nome) '
                    "VALUES (:t, 'azul')"
                ),
                {"t": tipo["cor"]},
            )
        await db.rollback()

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        desceu = await _catalogo(db, rascunho)
        assert desceu["coluna"] == []
        assert [n for n, _ in desceu["indices"]] == [
            "pk_produto_cadastros",
            "uq_produto_cadastros_tipo_nome",
        ]
        assert await _cadastros(estrutura=False) == {
            ("categoria", "Celular", "Celular"): None,
            ("cor", None, "Azul"): None,
        }
        n_tipos = (
            await db.execute(text(f'SELECT count(*) FROM "{rascunho}".produto_cadastro_tipos'))
        ).scalar_one()
        assert n_tipos == 2

        # Sobe de novo com a mesma carga.
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        assert await _cadastros() == esperado
        assert await _catalogo(db, rascunho) == await _catalogo(db, modelo)
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ================================================================ migration 0540

_MIGRATION_0540 = _RAIZ / "alembic" / "versions" / "0540_produto_cadastros_nome_por_tipo.py"


async def test_migration_0540_nome_unico_por_tipo_fora_da_composicao_e_do_modelo(
    db: AsyncSession,
):
    """Revisão da M-208 (item 1: "nos 4 tipos de hoje segue único por tipo"): depois da 0538 a
    Categoria (que tem centro desde a M-203) aceitava no banco o mesmo nome em dois centros — só a
    rota recusava. A 0540 volta a garantia por tipo em todo tipo fora da Composição e do Modelo
    (índice parcial com os ids deles), sem mexer no nome por centro desses dois."""
    spec = importlib.util.spec_from_file_location("migration_0540", _MIGRATION_0540)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert (mod.revision, mod.down_revision) == (
        "0540_produto_cadastros_nome_por_tipo",
        "0539_produto_regras_composicao_modelo",
    )
    assert mod.CHAVES_POR_CENTRO == CHAVES_POR_CENTRO
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0540"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # Como a 0539 deixou: produto_cadastros com o índice da 0538 (o do modelo).
    for t in ("produto_cadastro_tipos", "centros_custo", "produto_cadastros"):
        await db.execute(text(f'CREATE TABLE "{rascunho}".{t} (LIKE "{modelo}".{t} INCLUDING ALL)'))
    tipo = {c: uuid.uuid4() for c in ("categoria", "cor", "composicao", "modelo", None)}
    for chave, tid in tipo.items():
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".produto_cadastro_tipos (id, nome, chave) '
                "VALUES (:id, :nome, :chave)"
            ),
            {"id": tid, "nome": (chave or "material").title(), "chave": chave},
        )
    centro = {n: uuid.uuid4() for n in ("Celular", "Mala")}
    for nome, cid in centro.items():
        await db.execute(
            text(f'INSERT INTO "{rascunho}".centros_custo (id, nome) VALUES (:id, :nome)'),
            {"id": cid, "nome": nome},
        )

    async def inserir(chave, nome: str, centro_nome: str | None = None) -> None:
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".produto_cadastros (tipo_id, nome, centro_custo_id) '
                "VALUES (:t, :n, :c)"
            ),
            {"t": tipo[chave], "n": nome, "c": centro[centro_nome] if centro_nome else None},
        )

    await inserir("categoria", "Acessorios", "Celular")
    await inserir("composicao", "Kit 1", "Celular")
    await inserir("modelo", "M1 Listrada", "Mala")
    await inserir("cor", "Azul")
    await inserir(None, "Couro")
    await db.commit()

    def _rodar(conn, passo: str):
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            return getattr(mod, passo)()

    mod.SCHEMA = rascunho
    try:
        # O buraco de hoje: a mesma Categoria em outro centro passa no banco. (Sem acento: o
        # lower() do banco de teste, na collation C, não baixa letra acentuada.)
        await inserir("categoria", "ACESSORIOS", "Mala")
        await db.commit()
        # Com o repetido no banco, a 0540 para com a lista e não cria nada.
        conn = await db.connection()
        with pytest.raises(RuntimeError, match="Categoria: “(ACESSORIOS|Acessorios)” \\(2×\\)"):
            await conn.run_sync(_rodar, "upgrade")
        await db.rollback()
        await db.execute(
            text(f"DELETE FROM \"{rascunho}\".produto_cadastros WHERE nome = 'ACESSORIOS'")
        )
        await db.commit()

        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        indice = (
            await db.execute(
                text(
                    "SELECT indexdef FROM pg_indexes WHERE schemaname = :s "
                    "AND indexname = 'uq_produto_cadastros_tipo_nome_por_tipo'"
                ),
                {"s": rascunho},
            )
        ).scalar_one()
        assert "(tipo_id, lower((nome)::text))" in indice
        for chave in CHAVES_POR_CENTRO:
            assert str(tipo[chave]) in indice, chave
        # Categoria: o mesmo nome em outro centro (ou com outra grafia) não entra mais.
        with pytest.raises(IntegrityError, match="uq_produto_cadastros_tipo_nome_por_tipo"):
            await inserir("categoria", "acessorios", "Mala")
        await db.rollback()
        # Tipo criado na tela e a Cor: continuam únicos por tipo. (O LIKE dá outro nome ao índice
        # da 0538 no rascunho; qualquer um dos dois que pegue serve.)
        for chave, nome in ((None, "COURO"), ("cor", "azul")):
            with pytest.raises(IntegrityError, match="duplicate key"):
                await inserir(chave, nome)
            await db.rollback()
        # Composição e Modelo: o mesmo nome em outro centro passa; no mesmo, não (a 0538).
        await inserir("composicao", "Kit 1", "Mala")
        await inserir("modelo", "M1 Listrada", "Celular")
        await db.commit()
        with pytest.raises(IntegrityError, match="produto_cadastros_tipo_id_centro_custo_id"):
            await inserir("composicao", "KIT 1", "Celular")
        await db.rollback()

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        nomes = (
            await db.execute(
                text("SELECT indexname FROM pg_indexes WHERE schemaname = :s ORDER BY 1"),
                {"s": rascunho},
            )
        ).scalars()
        assert "uq_produto_cadastros_tipo_nome_por_tipo" not in list(nomes)
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


async def test_corrida_da_categoria_cai_no_indice_da_0540_e_responde_nome_repetido(
    client, make_user, auth_as, cena, db, monkeypatch
):
    """As duas gravações passam pela conferência da rota antes de gravar (a corrida): com o índice
    da 0540 (o schema de teste vem do modelo, que não o tem — sobe aqui com os ids da cena), a
    segunda Categoria com o mesmo nome em outro centro cai no banco e a rota responde o 409
    `nome_repetido` de sempre; a Composição segue aceitando o mesmo nome em outro centro."""
    from app.routers import produto_cadastros as rota

    spec = importlib.util.spec_from_file_location("migration_0540", _MIGRATION_0540)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    schema = Base.metadata.schema
    ids = [cena["tipo"][c].id for c in CHAVES_POR_CENTRO]
    await db.execute(
        text(
            f'CREATE UNIQUE INDEX {mod.INDICE} ON "{schema}".produto_cadastros '
            f"(tipo_id, lower(nome)) WHERE {mod.predicado(ids)}"
        )
    )
    await db.commit()
    try:
        await _admin(make_user, auth_as)

        async def ja_conferiu(*_a, **_k) -> None:
            return None

        monkeypatch.setattr(rota, "_sem_repetir_nome", ja_conferiu)
        r = await _novo(client, cena, "categoria", "CELULAR", "Mala")
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["code"] == "nome_repetido"
        assert (await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 1", "Celular")).status_code == 201
        assert (await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 1", "Mala")).status_code == 201
    finally:
        await db.rollback()
        await db.execute(text(f'DROP INDEX IF EXISTS "{schema}".{mod.INDICE}'))
        await db.commit()


# ================================================================ criar


async def test_composicao_e_modelo_exigem_um_centro_que_exista(client, make_user, auth_as, cena):
    await _admin(make_user, auth_as)
    for chave in CHAVES_POR_CENTRO:
        r = await _novo(client, cena, chave, "Kit 1", None)
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == {
            "code": "centro_obrigatorio",
            "mensagem": "Escolha o centro de custo.",
        }
        r = await client.post(
            CADS,
            json={
                "tipo_id": str(cena["tipo"][chave].id),
                "nome": "Kit 1",
                "centro_custo_id": "00000000-0000-0000-0000-000000000000",
            },
        )
        assert r.status_code == 404, r.text
        assert r.json()["detail"] == {
            "code": "centro_nao_encontrado",
            "mensagem": "Centro de custo não encontrado.",
        }


async def test_composicao_grava_a_estrutura_e_o_nome_e_unico_por_centro(
    client, make_user, auth_as, cena, db
):
    await _admin(make_user, auth_as)
    r = await _novo(
        client, cena, CHAVE_COMPOSICAO, " Kit  1 ", "Celular", estrutura="  +a001   +a002 "
    )
    assert r.status_code == 201, r.text
    corpo = r.json()
    cel = cena["cc"]["Celular"]
    assert (
        corpo["nome"],
        corpo["tipo_chave"],
        corpo["centro_custo"],
        corpo["centro_custo_id"],
        corpo["estrutura"],
        corpo["tabela"],
    ) == ("Kit 1", "composicao", "Celular", str(cel.id), "+a001 +a002", "Produtos 2")
    gravado = await db.get(ProdutoCadastro, UUID(corpo["id"]), populate_existing=True)
    assert (gravado.centro_custo_id, gravado.estrutura) == (cel.id, "+a001 +a002")
    # Estrutura vazia pode (fica vazia).
    r = await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 2", "Celular", estrutura="   ")
    assert r.status_code == 201 and r.json()["estrutura"] is None
    # O mesmo nome em outro centro (Insumos não tem raiz nem a caixinha: vale igual).
    r = await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 1", "Insumos", estrutura="+a001")
    assert r.status_code == 201, r.text
    # No mesmo centro, sem olhar maiúsculas: a recusa de hoje.
    r = await _novo(client, cena, CHAVE_COMPOSICAO, "KIT 1", "Celular")
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {
        "code": "nome_repetido",
        "mensagem": "Já existe “KIT 1” em Composição.",
    }
    # Modelo: a estrutura é ignorada; o mesmo nome do kit não conflita (outro tipo).
    r = await _novo(client, cena, CHAVE_MODELO, "Kit 1", "Celular", estrutura="+a009")
    assert r.status_code == 201, r.text
    assert (r.json()["estrutura"], r.json()["centro_custo"]) == (None, "Celular")
    gravado = await db.get(ProdutoCadastro, UUID(r.json()["id"]), populate_existing=True)
    assert gravado.estrutura is None
    # Nos tipos de antes, a estrutura e o centro são ignorados e o nome segue único no tipo.
    r = await _novo(client, cena, "cor", "Verde", "Celular", estrutura="+a001")
    assert r.status_code == 201, r.text
    assert (r.json()["estrutura"], r.json()["centro_custo_id"]) == (None, None)
    r = await _novo(client, cena, "categoria", "celular", "Mala")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido"


async def test_lista_traz_centro_e_estrutura_em_ordem_com_o_numero(
    client, make_user, auth_as, cena, db
):
    await _admin(make_user, auth_as)
    t, cc = cena["tipo"], cena["cc"]
    for nome, centro, estrutura in (
        ("Kit 10", "Celular", "+a010"),
        ("Kit 2", "Celular", "+a003"),
        ("Kit 1", "Celular", "+a001"),
        ("Kit 1", "Eletro", None),
    ):
        db.add(
            ProdutoCadastro(
                tipo_id=t[CHAVE_COMPOSICAO].id,
                nome=nome,
                centro_custo_id=cc[centro].id,
                estrutura=estrutura,
            )
        )
    for nome in (
        "P1 Brilho Listrada",
        "ME2 Executivo",
        "M6 Sorriso",
        "M1 Listrada",
        "ME1 Executivo",
    ):
        db.add(
            ProdutoCadastro(tipo_id=t[CHAVE_MODELO].id, nome=nome, centro_custo_id=cc["Mala"].id)
        )
    await db.commit()
    r = await client.get(CADS)
    assert r.status_code == 200, r.text
    linhas = r.json()["cadastros"]
    comp = [
        (c["centro_custo"], c["nome"], c["estrutura"])
        for c in linhas
        if c["tipo_chave"] == CHAVE_COMPOSICAO
    ]
    assert comp == [
        ("Celular", "Kit 1", "+a001"),
        ("Celular", "Kit 2", "+a003"),
        ("Celular", "Kit 10", "+a010"),
        ("Eletro", "Kit 1", None),
    ]
    mods = [
        (c["centro_custo"], c["nome"], c["estrutura"])
        for c in linhas
        if c["tipo_chave"] == CHAVE_MODELO
    ]
    assert mods == [
        ("Mala", "M1 Listrada", None),
        ("Mala", "M6 Sorriso", None),
        ("Mala", "ME1 Executivo", None),
        ("Mala", "ME2 Executivo", None),
        ("Mala", "P1 Brilho Listrada", None),
    ]
    assert all(
        c["centro_custo_id"] == str(cc["Mala"].id)
        for c in linhas
        if c["tipo_chave"] == CHAVE_MODELO
    )
    # Os tipos aparecem em A–Z, com a Tabela "Produtos 2".
    tipos = {x["chave"]: x for x in r.json()["tipos"]}
    assert tipos[CHAVE_COMPOSICAO]["tabela"] == tipos[CHAVE_MODELO]["tabela"] == "Produtos 2"
    # Os tipos de antes seguem como estavam (sem centro e sem estrutura fora da Categoria).
    cor = [c for c in linhas if c["tipo_chave"] == "cor"]
    assert [(c["nome"], c["centro_custo"], c["estrutura"]) for c in cor] == [("Azul", None, None)]


async def test_ordem_natural_sem_banco():
    nomes = ["Kit 10", "kit 2", "Kit 1", "P1 Arco", "ME2 Executivo", "M6 Sorriso", "ME1 X", "Kit"]
    assert sorted(nomes, key=pcomp.ordem_natural) == [
        "Kit",
        "Kit 1",
        "kit 2",
        "Kit 10",
        "M6 Sorriso",
        "ME1 X",
        "ME2 Executivo",
        "P1 Arco",
    ]
    # Nunca compara texto com número (nomes que começam por número, vazios, None).
    assert sorted(["10", "2", "", "a1", "a"], key=pcomp.ordem_natural) == ["", "2", "10", "a", "a1"]
    assert pcomp.ordem_natural(None) == pcomp.ordem_natural("")


# ================================================================ lápis


async def test_lapis_troca_nome_e_estrutura_e_o_centro_fica(client, make_user, auth_as, cena, db):
    await _admin(make_user, auth_as)
    kit = (
        await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 1", "Celular", estrutura="+a001")
    ).json()
    outro = (
        await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 2", "Celular", estrutura="+a003")
    ).json()
    await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 9", "Eletro")
    tipo = str(cena["tipo"][CHAVE_COMPOSICAO].id)
    # Só a estrutura (o lápis manda o tipo e o nome de sempre); o centro mandado é ignorado.
    r = await client.patch(
        f"{CADS}/{kit['id']}",
        json={
            "tipo_id": tipo,
            "nome": "Kit 1",
            "estrutura": " +a001+a002 ",
            "centro_custo_id": str(cena["cc"]["Mala"].id),
        },
    )
    assert r.status_code == 200, r.text
    assert (r.json()["estrutura"], r.json()["centro_custo"]) == ("+a001+a002", "Celular")
    # Sem mandar a estrutura, ela fica; o nome troca.
    r = await client.patch(f"{CADS}/{kit['id']}", json={"tipo_id": tipo, "nome": "Kit Um"})
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()["estrutura"]) == ("Kit Um", "+a001+a002")
    # Vazia apaga.
    r = await client.patch(f"{CADS}/{kit['id']}", json={"tipo_id": tipo, "estrutura": ""})
    assert r.status_code == 200 and r.json()["estrutura"] is None
    gravado = await db.get(ProdutoCadastro, UUID(kit["id"]), populate_existing=True)
    assert (gravado.nome, gravado.estrutura, gravado.centro_custo_id) == (
        "Kit Um",
        None,
        cena["cc"]["Celular"].id,
    )
    # O nome de outro do MESMO centro é recusado; o de outro centro passa.
    r = await client.patch(f"{CADS}/{kit['id']}", json={"tipo_id": tipo, "nome": "kit 2"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido"
    r = await client.patch(f"{CADS}/{kit['id']}", json={"tipo_id": tipo, "nome": "Kit 9"})
    assert r.status_code == 200, r.text
    assert outro["nome"] == "Kit 2"
    # Modelo: o lápis troca o nome; estrutura mandada é ignorada.
    mod = (await _novo(client, cena, CHAVE_MODELO, "M1 Listrada", "Mala")).json()
    r = await client.patch(
        f"{CADS}/{mod['id']}",
        json={"tipo_id": str(cena["tipo"][CHAVE_MODELO].id), "nome": "M1 Lis", "estrutura": "+x"},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["nome"], r.json()["estrutura"], r.json()["centro_custo"]) == (
        "M1 Lis",
        None,
        "Mala",
    )


async def test_entrar_pelo_lapis_e_recusado_e_sair_limpa_centro_e_estrutura(
    client, make_user, auth_as, cena, db, erp
):
    await _admin(make_user, auth_as)
    for chave in CHAVES_POR_CENTRO:
        r = await client.patch(
            f"{CADS}/{cena['azul'].id}", json={"tipo_id": str(cena["tipo"][chave].id)}
        )
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["code"] == "centro_obrigatorio"
    azul = await db.get(ProdutoCadastro, cena["azul"].id, populate_existing=True)
    assert azul.tipo_id == cena["tipo"]["cor"].id
    # Composição → Modelo também (o lápis não escolhe centro).
    kit = (
        await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 1", "Celular", estrutura="+a001")
    ).json()
    r = await client.patch(
        f"{CADS}/{kit['id']}", json={"tipo_id": str(cena["tipo"][CHAVE_MODELO].id)}
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "centro_obrigatorio"
    # Sair para a Cor (sem produto usando): o centro e a estrutura saem junto.
    r = await client.patch(f"{CADS}/{kit['id']}", json={"tipo_id": str(cena["tipo"]["cor"].id)})
    assert r.status_code == 200, r.text
    assert (r.json()["centro_custo_id"], r.json()["estrutura"]) == (None, None)
    gravado = await db.get(ProdutoCadastro, UUID(kit["id"]), populate_existing=True)
    assert (gravado.centro_custo_id, gravado.estrutura) == (None, None)


async def test_so_administrador_cria_edita_e_exclui(client, make_user, auth_as, cena, db):
    await _admin(make_user, auth_as)
    kit = (await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 1", "Celular")).json()
    auth_as(await make_user(permissions={"cadastro_produtos": {"view": True, "edit": True}}))
    assert (await _novo(client, cena, CHAVE_MODELO, "M1 Listrada", "Mala")).status_code == 403
    r = await client.patch(f"{CADS}/{kit['id']}", json={"nome": "Kit X"})
    assert r.status_code == 403
    assert (await client.delete(f"{CADS}/{kit['id']}")).status_code == 403
    # Quem vê a aba lê a lista; o menu, qualquer pessoa logada.
    assert (await client.get(CADS)).status_code == 200
    assert (await client.get(f"{CADS}/composicoes")).status_code == 200
    auth_as(await make_user(permissions={}))
    assert (await client.get(f"{CADS}/modelos")).status_code == 200
    assert (await db.get(ProdutoCadastro, UUID(kit["id"]), populate_existing=True)).nome == "Kit 1"


async def test_excluir_sem_produto_sai(client, make_user, auth_as, cena, db):
    await _admin(make_user, auth_as)
    kit = (await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 1", "Celular")).json()
    uso = (await client.get(f"{CADS}/{kit['id']}/uso")).json()
    assert uso["bloqueia"] is False
    assert (await client.delete(f"{CADS}/{kit['id']}")).status_code == 204
    assert await db.get(ProdutoCadastro, UUID(kit["id"]), populate_existing=True) is None


# ================================================================ menus


async def test_menus_composicoes_modelos_e_listas(client, make_user, auth_as, cena, db):
    await _admin(make_user, auth_as)
    k10 = (await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 10", "Celular", estrutura="+a1")).json()
    k2 = (await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 2", "Celular", estrutura="+a003")).json()
    ke = (await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 1", "Eletro")).json()
    m2 = (await _novo(client, cena, CHAVE_MODELO, "M2 Lisa", "Mala")).json()
    m1 = (await _novo(client, cena, CHAVE_MODELO, "M1 Listrada", "Mala")).json()
    auth_as(await make_user(permissions={}))
    cel, ele, mala = (str(cena["cc"][n].id) for n in ("Celular", "Eletro", "Mala"))
    r = await client.get(f"{CADS}/composicoes")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "composicoes": [
            {
                "id": k2["id"],
                "nome": "Kit 2",
                "centro_custo_id": cel,
                "centro_custo": "Celular",
                "estrutura": "+a003",
            },
            {
                "id": k10["id"],
                "nome": "Kit 10",
                "centro_custo_id": cel,
                "centro_custo": "Celular",
                "estrutura": "+a1",
            },
            {
                "id": ke["id"],
                "nome": "Kit 1",
                "centro_custo_id": ele,
                "centro_custo": "Eletro",
                "estrutura": None,
            },
        ]
    }
    r = await client.get(f"{CADS}/composicoes", params={"centro_custo_id": ele})
    assert [c["nome"] for c in r.json()["composicoes"]] == ["Kit 1"]
    r = await client.get(f"{CADS}/modelos")
    assert [
        (m["id"], m["nome"], m["centro_custo"], m["estrutura"]) for m in r.json()["modelos"]
    ] == [
        (m1["id"], "M1 Listrada", "Mala", None),
        (m2["id"], "M2 Lisa", "Mala", None),
    ]
    r = await client.get(f"{CADS}/modelos", params={"centro_custo_id": cel})
    assert r.json() == {"modelos": []}
    listas = (await client.get(f"{CADS}/listas")).json()
    assert [c["nome"] for c in listas["composicoes"]] == ["Kit 2", "Kit 10", "Kit 1"]
    assert [m["centro_custo_id"] for m in listas["modelos"]] == [mala, mala]
    # O que já existia não muda.
    assert listas["categorias"] == ["Celular"] and listas["tags_envio"] == [".sp"]


# ================================================================ Centro de custo


async def test_centro_com_composicao_ou_modelo_nao_sai(client, make_user, auth_as, cena):
    await _admin(make_user, auth_as)
    await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 1", "Insumos")
    await _novo(client, cena, CHAVE_COMPOSICAO, "Kit 2", "Insumos")
    await _novo(client, cena, CHAVE_MODELO, "M1", "Insumos")
    insumos = cena["cc"]["Insumos"]
    esperado = (
        "“Insumos” está em uso: 2 composições de produto e 1 modelo de produto. Só dá para "
        "excluir um centro de custo que ninguém usa."
    )
    uso = (await client.get(f"/api/centros-custo/{insumos.id}/uso")).json()
    assert (uso["bloqueia"], uso["mensagem"]) == (True, esperado)
    r = await client.delete(f"/api/centros-custo/{insumos.id}")
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["mensagem"] == esperado
    # A Categoria continua "categoria de produto" (a do Celular).
    cel = cena["cc"]["Celular"]
    await _novo(client, cena, CHAVE_MODELO, "M9", "Celular")
    uso = (await client.get(f"/api/centros-custo/{cel.id}/uso")).json()
    assert "1 categoria de produto" in uso["mensagem"] and "1 modelo de produto" in uso["mensagem"]
