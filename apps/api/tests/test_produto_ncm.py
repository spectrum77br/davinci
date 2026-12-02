"""M-273 parte A (02/12/2026): o NCM no cadastro do produto (servidor do Estoque).

Pedido do dono: "o NCM vai ser digitado dentro do produto no estoque". Cobre:
- a migration 0550 (depois da 0547, uma ponta só): a coluna `produto_regras.ncm` (varchar(8)) e o
  CHECK `ck_produto_regras_ncm` sobem iguais ao modelo, vazias (sem carga) e com o CHECK validado;
  o banco recusa 7/9 números, letra e zeros; desce e sobe de novo;
- o GET devolve os 8 algarismos ou null (também sem registro); a resposta do PUT, já gravado;
- o PUT: com e sem pontos, espaços e hífens; 7 e 9 números, letra, zeros, número em vez de texto
  e "só pontos" recusados com a mensagem do pedido (400 `ncm_invalido`, nada gravado — nem o outro
  campo do mesmo PUT); "", só espaços e null apagam; código sem registro como a Cor; sem a chave,
  o NCM fica;
- vale pelo código sem a tag (dg053.ci = dg053.sp) e o kit tem o seu (não herda das peças);
- o PUT da DUIMP não mexe no NCM, e o contrário; só administrador grava; quem só vê lê;
- a lista não ganha o campo; o Histórico mostra "NCM".
O exemplo do pedido: dg053.ci, NCM 8517.13.00. Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import leitura, nomes
from app.models import (
    Base,
    HistoricoAlteracao,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    UserRole,
)
from app.models import produto_regras as modelo_regras
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.security.jwt import issue_session_token
from app.services import produto_ncm as pncm
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

ROTA = "/api/produto-regras"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
MSG = "NCM inválido: use os 8 números, com ou sem pontos (ex.: 8517.13.00). Nada foi gravado."
_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0550_produto_regras_ncm.py"


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """A lista "Tag de envio" (a chave sku_base), um administrador e quem só vê."""
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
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
    return SimpleNamespace(admin=admin, leitor=leitor)


async def _get(client: AsyncClient, sku: str) -> dict:
    r = await client.get(f"{ROTA}/{sku}")
    assert r.status_code == 200, r.text
    return r.json()


async def _put(client: AsyncClient, sku: str, corpo: dict):
    return await client.put(f"{ROTA}/{sku}", json=corpo)


async def _guardado(db: AsyncSession, base: str) -> str | None:
    regra = await db.get(ProdutoRegra, base, populate_existing=True)
    return regra.ncm if regra is not None else None


# ================================================================ a regra (services/produto_ncm)


def test_limpar_com_e_sem_pontos_espacos_e_hifens():
    for digitado in (
        "8517.13.00",
        "85171300",
        "8517 13 00",
        "8517-13-00",
        " 8517.13-00 ",
        "8517.1300",
        "8517 13–00",  # espaço não separável e travessão curto (o corretor do Mac)
    ):
        assert pncm.limpar(digitado) == "85171300", digitado
    for vazio in (None, "", "   ", "\t\n"):
        assert pncm.limpar(vazio) is None, repr(vazio)
    for ruim in (
        "8517130",  # 7 números
        "851713001",  # 9 números
        "8517.13.0A",  # letra
        "00000000",
        "0000.00.00",
        "...",
        "-",
        "8517/13/00",
        "8517,13,00",
        "８５１７１３００",  # algarismos de largura cheia não são os 8 números
        85171300,
        8517.13,
        True,
        ["85171300"],
        {"ncm": "85171300"},
    ):
        with pytest.raises(pncm.NcmInvalidoError) as e:
            pncm.limpar(ruim)
        assert str(e.value) == MSG, repr(ruim)
    assert pncm.formatar("85171300") == "8517.13.00"
    assert pncm.formatar(None) is None and pncm.formatar("  ") is None
    assert pncm.formatar("85") == "85"


# ================================================================ leitura


async def test_get_vem_null_sem_registro(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    d = await _get(client, "dg053.ci")
    assert d["ncm"] is None and d["sku_base"] == "dg053"
    assert await db.get(ProdutoRegra, "dg053") is None


# ================================================================ gravação


async def test_grava_com_e_sem_pontos_e_a_resposta_traz_o_gravado(
    client, auth_as, cena, db: AsyncSession
):
    """O exemplo do pedido: dg053.ci com 8517.13.00 → 85171300 (o GET e o PUT devolvem só os
    algarismos)."""
    auth_as(cena.admin)
    for digitado in ("8517.13.00", "85171300", "8517 13 00", "8517-13-00", " 8517.13.00 "):
        assert (await _put(client, "dg053.ci", {"ncm": None})).status_code == 200
        r = await _put(client, "dg053.ci", {"ncm": digitado})
        assert r.status_code == 200, (digitado, r.text)
        assert r.json()["ncm"] == "85171300", digitado
        assert await _guardado(db, "dg053") == "85171300"
        assert (await _get(client, "dg053.ci"))["ncm"] == "85171300"
    r = await _put(client, "dg053.ci", {"ncm": "9503.00.80"})
    assert r.status_code == 200 and r.json()["ncm"] == "95030080"


async def test_7_e_9_numeros_letra_e_zeros_recusados_e_o_antigo_fica(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    assert (await _put(client, "dg053.ci", {"ncm": "8517.13.00"})).status_code == 200
    for ruim in (
        "8517130",
        "851713001",
        "8517.13.0A",
        "NCM 85171300",
        "00000000",
        "0000.00.00",
        "...",
        85171300,
        True,
        ["85171300"],
    ):
        r = await _put(client, "dg053.ci", {"ncm": ruim})
        assert r.status_code == 400, ruim
        assert r.json()["detail"] == {"code": "ncm_invalido", "message": MSG}, ruim
        assert await _guardado(db, "dg053") == "85171300", ruim
    # A recusa não grava o outro campo do mesmo PUT.
    r = await _put(client, "dg053.ci", {"ncm": "123", "duimp_padrao": "DUIMP 26BR1"})
    assert r.status_code == 400
    regra = await db.get(ProdutoRegra, "dg053", populate_existing=True)
    assert (regra.ncm, regra.duimp_padrao) == ("85171300", None)


async def test_vazio_so_espacos_e_null_apagam_e_sem_registro_como_a_cor(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    # Apagar o que não existe não cria registro.
    for vazio in (None, "", "  "):
        r = await _put(client, "z2826", {"ncm": vazio})
        assert r.status_code == 200 and r.json()["ncm"] is None, repr(vazio)
    assert await db.get(ProdutoRegra, "z2826") is None
    for vazio in ("", "   ", None):
        assert (await _put(client, "z2826", {"ncm": "8517.13.00"})).status_code == 200
        assert await _guardado(db, "z2826") == "85171300"
        r = await _put(client, "z2826", {"ncm": vazio})
        assert r.status_code == 200, (vazio, r.text)
        assert r.json()["ncm"] is None, repr(vazio)
        regra = await db.get(ProdutoRegra, "z2826", populate_existing=True)
        assert regra is not None and regra.ncm is None


async def test_put_sem_a_chave_e_a_duimp_nao_mexem_no_ncm_e_o_contrario(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    assert (await _put(client, "dg053.ci", {"ncm": "8517.13.00"})).status_code == 200
    # PUT da DUIMP (sem a chave ncm): o NCM fica (ausente não é null).
    r = await _put(client, "dg053.ci", {"duimp_padrao": "produto importado duimp 26BR0001329175-1"})
    assert r.status_code == 200, r.text
    assert r.json()["ncm"] == "85171300"
    assert r.json()["duimp_padrao"] == "produto importado duimp 26BR0001329175-1"
    # E o contrário: o NCM não mexe na DUIMP nem nos outros.
    assert (await _put(client, "dg053.ci", {"margem_min": 0.1})).status_code == 200
    d = (await _put(client, "dg053.ci", {"ncm": "9503.00.80"})).json()
    assert (d["ncm"], d["duimp_padrao"], d["margem_min"]) == (
        "95030080",
        "produto importado duimp 26BR0001329175-1",
        0.1,
    )
    d = (await _put(client, "dg053.ci", {"ncm": None})).json()
    assert (d["ncm"], d["duimp_padrao"], d["margem_min"]) == (
        None,
        "produto importado duimp 26BR0001329175-1",
        0.1,
    )
    # Apagar a DUIMP não mexe no NCM.
    assert (await _put(client, "dg053.ci", {"ncm": "85171300"})).status_code == 200
    d = (await _put(client, "dg053.ci", {"duimp_padrao": None})).json()
    assert (d["ncm"], d["duimp_padrao"]) == ("85171300", None)


async def test_vale_pelo_codigo_sem_a_tag_e_o_kit_tem_o_seu(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    r = await _put(client, "dg053.ci", {"ncm": "8517.13.00"})
    assert r.status_code == 200 and r.json()["sku_base"] == "dg053"
    for outra in ("dg053.sp", "DG053.RA", "dg053"):
        assert (await _get(client, outra))["ncm"] == "85171300", outra
    # O kit tem o seu: não herda das peças nem passa para elas.
    assert (await _get(client, "dg053.ci+a001.ci"))["ncm"] is None
    r = await _put(client, "dg053.sp+a001.sp", {"ncm": "8517.62.77"})
    assert r.status_code == 200 and r.json()["sku_base"] == "dg053+a001"
    assert (await _get(client, "dg053.ci+a001.ci"))["ncm"] == "85176277"
    assert (await _get(client, "dg053.ci"))["ncm"] == "85171300"
    assert (await _get(client, "a001.ci"))["ncm"] is None
    assert await _guardado(db, "dg053") == "85171300"
    assert await _guardado(db, "dg053+a001") == "85176277"


async def test_so_o_administrador_grava_e_quem_ve_le(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    assert (await _put(client, "dg053.ci", {"ncm": "8517.13.00"})).status_code == 200
    auth_as(cena.leitor)
    d = await _get(client, "dg053.sp")
    assert d["ncm"] == "85171300" and d["pode_editar"] is False
    for v in ("9503.00.80", None, ""):
        assert (await _put(client, "dg053.ci", {"ncm": v})).status_code == 403, v
    assert (await _put(client, "z2826", {"ncm": "85171300"})).status_code == 403
    assert await _guardado(db, "dg053") == "85171300"
    assert await db.get(ProdutoRegra, "z2826") is None


async def test_lista_nao_ganha_o_campo_e_chave_parecida_recusada(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    assert (await _put(client, "dg053.ci", {"ncm": "8517.13.00"})).status_code == 200
    r = await client.post(f"{ROTA}/lista", json={"produtos": [{"sku": "dg053.ci"}]})
    assert r.status_code == 200, r.text
    assert not any("ncm" in k for k in r.json()["produtos"]["dg053.ci"])
    for chave in ("NCM", "ncm_produto", "tax_ncm"):
        r = await _put(client, "z2826", {chave: "85171300"})
        assert r.status_code == 400, chave
        assert r.json()["detail"]["code"] == "campo_desconhecido", chave
    assert await db.get(ProdutoRegra, "z2826") is None


async def test_historico_mostra_ncm(client, db: AsyncSession, cena):
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    assert (await _put(client, "dg053.ci", {"ncm": "8517.13.00"})).status_code == 200
    assert (await _put(client, "dg053.ci", {"ncm": ""})).status_code == 200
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
    mudou = next(c for c in leitura.campos(alteracoes[1], fk) if c["campo"] == "ncm")
    assert mudou == {"campo": "ncm", "nome": "NCM", "antes": "85171300", "depois": "—"}
    assert alteracoes[1].rotulo == "dg053"
    assert nomes.nome_campo("ncm") == "NCM"


async def test_o_banco_recusa_ncm_fora_do_formato(db: AsyncSession):
    """O CHECK do banco (o mesmo da migration): só 8 algarismos, não todos zero; vazio passa."""
    db.add(ProdutoRegra(sku_base="z1", ncm="85171300"))
    db.add(ProdutoRegra(sku_base="z2", ncm=None))
    await db.commit()
    for ruim in ("8517130", "8517.130", "abcdefgh", "00000000", "8517130a", ""):
        with pytest.raises(IntegrityError):
            await db.execute(
                text(f"UPDATE \"{TEST_SCHEMA}\".produto_regras SET ncm = :v WHERE sku_base = 'z1'"),
                {"v": ruim},
            )
        await db.rollback()
    assert await _guardado(db, "z1") == "85171300"


# ================================================================ migration 0550


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0550", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0550_depois_da_0547_e_uma_ponta_so():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _carregar()
    assert (mod.revision, mod.down_revision) == ("0550_produto_regras_ncm", "0547_estoque_saidas")
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    # Uma ponta só: com duas, o `alembic upgrade head` do deploy recusa.
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    assert mod.TAMANHO == modelo_regras.NCM_TAMANHO == 8
    assert mod.CHECK_NCM == modelo_regras.CHECK_NCM
    # Tabela quente: trava curta, CHECK NOT VALID e validado à parte.
    fonte = _MIGRATION.read_text(encoding="utf-8")
    assert "SET LOCAL lock_timeout = '5s'" in fonte
    assert "NOT VALID" in fonte and "VALIDATE CONSTRAINT" in fonte


async def _coluna(db: AsyncSession, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT column_name, data_type, character_maximum_length, is_nullable, "
                    "column_default FROM information_schema.columns WHERE table_schema = :s "
                    "AND table_name = 'produto_regras' AND column_name = 'ncm'"
                ),
                {"s": schema},
            )
        ).all()
    ]


async def _check(db: AsyncSession, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT c.conname, pg_get_constraintdef(c.oid), c.convalidated"
                    " FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid"
                    " JOIN pg_namespace n ON n.oid = t.relnamespace"
                    " WHERE n.nspname = :s AND t.relname = 'produto_regras'"
                    " AND c.conname = 'ck_produto_regras_ncm'"
                ),
                {"s": schema},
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


async def test_migration_0550_sobe_igual_ao_modelo_vazia_valida_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0550"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".produto_regras'
            f' (LIKE "{modelo}".produto_regras INCLUDING ALL)'
        )
    )
    # Sem a coluna (o CHECK dela sai junto): o estado da 0547.
    await db.execute(text(f'ALTER TABLE "{rascunho}".produto_regras DROP COLUMN ncm'))
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".produto_regras (sku_base, duimp_padrao, modelo)'
            " VALUES ('dg053', 'x', 'M2')"
        )
    )
    await db.commit()
    mod.SCHEMA = rascunho
    tabela = f'"{rascunho}".produto_regras'
    try:
        assert await _coluna(db, rascunho) == [] and await _check(db, rascunho) == []
        await _passo(db, mod, "upgrade")
        feito = await _coluna(db, rascunho)
        assert feito == [("ncm", "character varying", 8, "YES", None)]
        assert feito == await _coluna(db, modelo)
        ck = await _check(db, rascunho)
        assert len(ck) == 1 and ck[0][2] is True  # validado (não ficou NOT VALID)
        assert ck == await _check(db, modelo)
        # Sem carga: a linha de antes fica com o NCM vazio e o resto igual.
        assert (
            await db.execute(text(f"SELECT sku_base, duimp_padrao, modelo, ncm FROM {tabela}"))
        ).all() == [("dg053", "x", "M2", None)]
        await db.execute(text(f"UPDATE {tabela} SET ncm = '85171300'"))
        await db.commit()
        for ruim in ("8517130", "00000000", "8517130a"):
            with pytest.raises(IntegrityError):
                await db.execute(text(f"UPDATE {tabela} SET ncm = :v"), {"v": ruim})
            await db.rollback()
        with pytest.raises(Exception, match="too long"):
            await db.execute(text(f"UPDATE {tabela} SET ncm = '851713001'"))
        await db.rollback()
        await _passo(db, mod, "downgrade")
        assert await _coluna(db, rascunho) == [] and await _check(db, rascunho) == []
        assert (
            await db.execute(text(f"SELECT sku_base, duimp_padrao, modelo FROM {tabela}"))
        ).all() == [("dg053", "x", "M2")]
        await _passo(db, mod, "upgrade")
        assert await _coluna(db, rascunho) == feito
        assert await _check(db, rascunho) == ck
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
