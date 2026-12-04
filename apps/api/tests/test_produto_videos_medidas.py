"""M-452 (04/12/2026): o link de Vídeos medidas no servidor do cadastro do Estoque.

Cobre a migration 0565 (sobe igual ao modelo, vazia; não desce com link gravado), a gravação, a
leitura e a recusa do link pelo GET/PUT de /api/produto-regras, quem grava e quem lê, a tag de envio
e o Histórico. Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import leitura
from app.models import (
    Base,
    HistoricoAlteracao,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    UserRole,
)
from app.models import produto_regras as modelo_regras
from app.models.produto_cadastro import CHAVE_COR, CHAVE_TAG_ENVIO
from app.security.jwt import issue_session_token
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

ROTA = "/api/produto-regras"
CAMPO = "videos_medidas_url"
LINK = "https://mega.nz/file/AbC#xyz"
MSG_LINK = "Cole um link que comece com https://"
MSG_LONGO = "Link muito longo (até 500 letras)"
_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0565_produto_videos_medidas.py"


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """A lista "Tag de envio" (a chave sku_base), uma Cor, um administrador e quem só vê."""
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    tipo_cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    db.add_all([tag, tipo_cor])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in (".ci", ".ra", ".sp"))
    branca = ProdutoCadastro(tipo_id=tipo_cor.id, nome="Branca")
    db.add(branca)
    await db.commit()
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
    await db.commit()
    return SimpleNamespace(admin=admin, leitor=leitor, branca=branca)


async def _get(client: AsyncClient, sku: str) -> dict:
    r = await client.get(f"{ROTA}/{sku}")
    assert r.status_code == 200, r.text
    return r.json()


async def _put(client: AsyncClient, sku: str, corpo: dict):
    return await client.put(f"{ROTA}/{sku}", json=corpo)


async def _guardado(db: AsyncSession, base: str) -> str | None:
    regra = await db.get(ProdutoRegra, base, populate_existing=True)
    return regra.videos_medidas_url if regra is not None else None


async def _recusa(client: AsyncClient, sku: str, valor, mensagem: str) -> None:
    # json.dumps: o httpx não manda surrogate solto, que o JSON em ASCII aceita.
    r = await client.put(
        f"{ROTA}/{sku}",
        content=json.dumps({CAMPO: valor}),
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 400, (valor, r.text)
    assert r.json()["detail"] == {"code": "videos_medidas_url_invalido", "message": mensagem}, valor


async def test_grava_sem_as_pontas_le_e_apaga(client, auth_as, cena, db: AsyncSession):
    """O exemplo do pedido (b057.20). Código sem registro: o primeiro link cria o do sku_base;
    apagar o que não existe não cria."""
    auth_as(cena.admin)
    assert (await _get(client, "b057.20"))[CAMPO] is None
    assert (await _put(client, "b057.20", {CAMPO: None})).status_code == 200
    assert await db.get(ProdutoRegra, "b057.20") is None
    for vazio in (None, "", "   ", "\t \n"):
        r = await _put(client, "b057.20", {CAMPO: f" {LINK} "})
        assert r.status_code == 200, r.text
        assert r.json()[CAMPO] == LINK
        assert await _guardado(db, "b057.20") == LINK
        assert (await _get(client, "b057.20"))[CAMPO] == LINK
        r = await _put(client, "b057.20", {CAMPO: vazio})
        assert r.status_code == 200, (vazio, r.text)
        assert r.json()[CAMPO] is None, vazio
        assert await _guardado(db, "b057.20") is None, vazio


async def test_qualquer_site_https_vale(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    for link in (
        "HTTPS://mega.nz/file/x",
        "https://youtu.be/abc?t=1&x=%20",
        "https://drive.google.com/vídeo",
        f"\n{LINK}\t",
    ):
        r = await _put(client, "b057.20", {CAMPO: link})
        assert r.status_code == 200, (link, r.text)
        assert r.json()[CAMPO] == link.strip()
        assert await _guardado(db, "b057.20") == link.strip()


async def test_o_que_nao_e_link_https_e_recusado_sem_gravar(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    assert (await _put(client, "b057.20", {CAMPO: LINK})).status_code == 200
    for ruim in (
        "mega.nz/file/x",
        "http://mega.nz/file/x",
        "javascript:alert(1)//https://mega.nz",
        # sem nome de site
        "https",
        "https://",
        "https:///file/x",
        "https:mega.nz",
        "https://?x=1",
        "https://:443/x",
        # o urlparse levanta ValueError
        "https://[x",
        "https://[x]/y",
        "https://mega.nz℀/x",
        # espaço, quebra de linha, aspas, < e >
        "https://mega.nz/file/A b",
        "https://mega.nz/file/A b",
        "https://mega.nz/file/A\nb",
        "https://mega.nz/file/A\tb",
        'https://x" onmouseover="alert(1)',
        "https://mega.nz/file/A'b",
        "https://mega.nz/file/<b",
        "https://mega.nz/file/b>",
        # caractere de controle, NUL e surrogate solto (viravam erro 500 no Postgres)
        "https://mega.nz/a\u0000b",
        f"{LINK}\u0000",
        "https://mega.nz/a\x7fb",
        "https://mega.nz/a\ud800b",
        # o que não é texto
        123,
        0,
        True,
        False,
        [LINK],
        [],
        {"url": LINK},
    ):
        await _recusa(client, "b057.20", ruim, MSG_LINK)
        assert await _guardado(db, "b057.20") == LINK, ruim
    # A recusa também não grava o outro campo do mesmo PUT.
    r = await _put(client, "b057.20", {CAMPO: "x", "cor_id": str(cena.branca.id)})
    assert r.status_code == 400
    regra = await db.get(ProdutoRegra, "b057.20", populate_existing=True)
    assert regra.cor_id is None


async def test_500_letras_grava_501_recusa(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    quinhentas = "https://mega.nz/" + "a" * 484
    assert len(quinhentas) == 500
    r = await _put(client, "b057.20", {CAMPO: f"  {quinhentas}  "})  # as pontas não contam
    assert r.status_code == 200, r.text
    assert await _guardado(db, "b057.20") == quinhentas
    await _recusa(client, "b057.20", quinhentas + "a", MSG_LONGO)
    assert await _guardado(db, "b057.20") == quinhentas


async def test_put_sem_o_campo_nao_apaga_e_o_campo_nao_mexe_nos_outros(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    assert (await _put(client, "b057.20", {CAMPO: LINK})).status_code == 200
    r = await _put(client, "b057.20", {"cor_id": str(cena.branca.id), "margem_min": 0.1})
    assert r.status_code == 200, r.text
    assert r.json()[CAMPO] == LINK
    assert await _guardado(db, "b057.20") == LINK
    d = (await _put(client, "b057.20", {CAMPO: None})).json()
    assert (d[CAMPO], d["cor"], d["margem_min"]) == (None, "Branca", 0.1)


async def test_mesmo_registro_com_e_sem_a_tag_de_envio(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    r = await _put(client, "b057.20.sp", {CAMPO: LINK})
    assert r.status_code == 200, r.text
    assert r.json()["sku_base"] == "b057.20"
    for sku in ("b057.20", "b057.20.ci", "B057.20.SP"):
        assert (await _get(client, sku))[CAMPO] == LINK, sku
    assert (await _get(client, "b057.24"))[CAMPO] is None  # outro tamanho é outro produto
    assert (await _put(client, "b057.20", {CAMPO: None})).status_code == 200
    assert (await _get(client, "b057.20.sp"))[CAMPO] is None
    assert (await db.execute(select(ProdutoRegra.sku_base))).scalars().all() == ["b057.20"]


async def test_so_o_administrador_grava_e_quem_ve_le(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    assert (await _put(client, "b057.20", {CAMPO: LINK})).status_code == 200
    auth_as(cena.leitor)
    d = await _get(client, "b057.20")
    assert d[CAMPO] == LINK and d["pode_editar"] is False
    for valor in ("https://youtu.be/x", None):
        assert (await _put(client, "b057.20", {CAMPO: valor})).status_code == 403
    assert await _guardado(db, "b057.20") == LINK


async def test_historico_mostra_videos_medidas_com_antes_e_depois(client, db: AsyncSession, cena):
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    outro = "https://youtu.be/x"
    for valor in (LINK, outro):
        assert (await _put(client, "b057.20", {CAMPO: valor})).status_code == 200
    alteracoes = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela == "produto_regras")
                .order_by(HistoricoAlteracao.id)
            )
        )
        .scalars()
        .all()
    )
    assert [a.operacao for a in alteracoes] == ["I", "U"]
    fk = await leitura.nomes_de_fk(db, alteracoes)
    mudou = next(c for c in leitura.campos(alteracoes[1], fk) if c["campo"] == CAMPO)
    assert mudou == {"campo": CAMPO, "nome": "Vídeos medidas", "antes": LINK, "depois": outro}


# ================================================================ migration 0565


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0565", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _coluna(db: AsyncSession, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT data_type, character_maximum_length, is_nullable, column_default "
                    "FROM information_schema.columns WHERE table_schema = :s "
                    "AND table_name = 'produto_regras' AND column_name = :c"
                ),
                {"s": schema, "c": CAMPO},
            )
        ).all()
    ]


async def _passo(db: AsyncSession, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def test_migration_0565_sobe_vazia_e_so_desce_sem_link(db: AsyncSession):
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    # Uma ponta só: com duas, o `alembic upgrade head` do deploy recusa.
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    mod = _carregar()
    assert mod.TAMANHO == modelo_regras.VIDEOS_MEDIDAS_URL_MAX == 500

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0565"
    tabela = f'"{rascunho}".produto_regras'
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE {tabela} (LIKE "{modelo}".produto_regras INCLUDING ALL)'))
    await db.execute(text(f"ALTER TABLE {tabela} DROP COLUMN {CAMPO}"))
    await db.execute(
        text(
            f"INSERT INTO {tabela} (sku_base, duimp_padrao, modelo) VALUES"
            " ('b057.20', 'x', 'M2'), ('dg019', NULL, NULL)"
        )
    )
    await db.commit()
    mod.SCHEMA = rascunho

    async def linhas() -> list[dict]:
        r = await db.execute(text(f"SELECT * FROM {tabela} ORDER BY sku_base"))
        return [dict(x) for x in r.mappings()]

    antes = await linhas()
    try:
        await _passo(db, mod, "upgrade")
        assert await _coluna(db, rascunho) == [("character varying", 500, "YES", None)]
        assert await _coluna(db, rascunho) == await _coluna(db, modelo)
        assert await linhas() == [{**x, CAMPO: None} for x in antes]
        # Com link gravado: para, avisa e nada muda.
        await db.execute(
            text(f"UPDATE {tabela} SET {CAMPO} = :v WHERE sku_base = 'dg019'"), {"v": LINK}
        )
        await db.commit()
        com_link = await linhas()
        with pytest.raises(RuntimeError, match=r"A 0565 não desce: há 1 produto"):
            await _passo(db, mod, "downgrade")
        await db.rollback()
        assert await linhas() == com_link
        # Sem nenhum link: desce e sobe de novo.
        await db.execute(text(f"UPDATE {tabela} SET {CAMPO} = NULL"))
        await db.commit()
        await _passo(db, mod, "downgrade")
        assert await _coluna(db, rascunho) == []
        assert await linhas() == antes
        await _passo(db, mod, "upgrade")
        assert await linhas() == [{**x, CAMPO: None} for x in antes]
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
