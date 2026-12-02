"""M-250 (02/12/2026): o Produto modelo fabricante no servidor do cadastro do Produtos 2.

Pedido do dono: "colocar um campo 'produto modelo fabricante'". Cobre:
- a migration 0546 (depois da 0545, uma ponta só): a coluna
  `produto_regras.produto_modelo_fabricante` sobe igual ao modelo, vazia (sem carga), desce e sobe
  de novo;
- o GET devolve o texto guardado ou null (também sem registro); a resposta do PUT, já gravado;
- o PUT: sem os espaços das pontas; 60 letras grava, 61 recusa com "O texto pode ter até 60
  letras." e o valor antigo fica; "", só espaços e null apagam; número (e o que não é texto)
  recusado; código sem registro grava e apaga como a Cor; PUT sem a chave não muda o campo;
- vale pelo código sem a tag (dg115.ci = dg115.sp) e o kit tem o seu (não herda das peças);
- a Cor não mexe no campo, e o contrário; só administrador grava; quem só vê lê;
- `china` (o modelo da Importação) continua igual e nada é copiado de lá; a lista não ganha o
  campo; chave desconhecida continua recusada;
- o Histórico mostra "Produto modelo fabricante".
O exemplo do pedido: b001.8 (Mala Lisa M2 tamanho 8 - Branca), china.modelo "DT-LG014"; z2826
(Uranyx C3 16.128) sem china. Só dados FALSOS; nenhuma rede.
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
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import leitura, nomes
from app.models import (
    Base,
    HistoricoAlteracao,
    ImportProduct,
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
CAMPO = "produto_modelo_fabricante"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
MSG_60 = "O texto pode ter até 60 letras."
_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0546_produto_modelo_fabricante.py"


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """A lista "Tag de envio" (a chave sku_base), uma Cor, um administrador, quem só vê e a
    Importação do exemplo (b001.8 com o modelo da China)."""
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    tipo_cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    db.add_all([tag, tipo_cor])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    branca = ProdutoCadastro(tipo_id=tipo_cor.id, nome="Branca")
    db.add(branca)
    db.add(
        ImportProduct(
            sku="b001.8", fornecedor="dtluggage", modelo_china="DT-LG014", cor_china="DT16"
        )
    )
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
    return regra.produto_modelo_fabricante if regra is not None else None


# ================================================================ leitura


async def test_get_vem_null_sem_registro_e_china_continua_a_da_importacao(client, auth_as, cena):
    auth_as(cena.admin)
    b001 = await _get(client, "b001.8")
    assert b001[CAMPO] is None
    assert b001["china"] == {"modelo": "DT-LG014", "cor": "DT16", "fornecedor": "DT Luggage"}
    z = await _get(client, "z2826")
    assert z[CAMPO] is None and z["china"] is None


# ================================================================ gravação


async def test_b001_grava_sem_as_pontas_apaga_com_vazio_e_china_fica_igual(
    client, auth_as, cena, db: AsyncSession
):
    """O exemplo do pedido: " DT-LG014 B " guarda "DT-LG014 B"; "" volta a null; nada é copiado
    da Importação e ela não muda."""
    auth_as(cena.admin)
    china = (await _get(client, "b001.8"))["china"]
    r = await _put(client, "b001.8", {CAMPO: " DT-LG014 B "})
    assert r.status_code == 200, r.text
    # A resposta do PUT já traz o valor gravado.
    assert r.json()[CAMPO] == "DT-LG014 B" and r.json()["china"] == china
    assert await _guardado(db, "b001.8") == "DT-LG014 B"
    assert (await _get(client, "b001.8"))[CAMPO] == "DT-LG014 B"
    r = await _put(client, "b001.8", {CAMPO: ""})
    assert r.status_code == 200, r.text
    assert r.json()[CAMPO] is None and r.json()["china"] == china
    assert await _guardado(db, "b001.8") is None


async def test_60_letras_grava_61_recusa_e_o_antigo_fica(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    sessenta = "A" * 60
    r = await _put(client, "z2826", {CAMPO: sessenta})
    assert r.status_code == 200, r.text
    assert r.json()[CAMPO] == sessenta
    # Os espaços das pontas não contam: 60 letras com espaços em volta gravam (sem eles).
    com_pontas = "  " + "B" * 60 + "  "
    r = await _put(client, "z2826", {CAMPO: com_pontas})
    assert r.status_code == 200, r.text
    assert await _guardado(db, "z2826") == "B" * 60
    # Letras com acento contam uma cada (caracteres).
    acentos = "Ç" * 60
    assert (await _put(client, "z2826", {CAMPO: acentos})).status_code == 200
    assert await _guardado(db, "z2826") == acentos
    for ruim in ("C" * 61, " " + "D" * 61 + " ", "x" * 30 + " " * 2 + "y" * 30):
        r = await _put(client, "z2826", {CAMPO: ruim})
        assert r.status_code == 400, ruim
        assert r.json()["detail"] == {
            "code": "produto_modelo_fabricante_invalido",
            "message": MSG_60,
        }
        assert await _guardado(db, "z2826") == acentos


async def test_vazio_so_espacos_e_null_apagam(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    for vazio in ("", "   ", None, "\t \n"):
        assert (await _put(client, "z2826", {CAMPO: "C3 16.128"})).status_code == 200
        assert await _guardado(db, "z2826") == "C3 16.128"
        r = await _put(client, "z2826", {CAMPO: vazio})
        assert r.status_code == 200, (vazio, r.text)
        assert r.json()[CAMPO] is None, vazio
        assert await _guardado(db, "z2826") is None, vazio


async def test_o_que_nao_e_texto_e_recusado_sem_gravar(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    assert (await _put(client, "b001.8", {CAMPO: "DT-LG014 B"})).status_code == 200
    for ruim in (123, 12.5, True, ["DT"], {"x": 1}, 0):
        r = await _put(client, "b001.8", {CAMPO: ruim})
        assert r.status_code == 400, ruim
        detalhe = r.json()["detail"]
        assert detalhe["code"] == "produto_modelo_fabricante_invalido", ruim
        assert detalhe["message"], ruim
        assert await _guardado(db, "b001.8") == "DT-LG014 B", ruim
    # 02/12/2026: caractere de controle no meio (NUL, quebra de linha, tabulação) é recusado com 400
    # no formato da rota (o NUL virava 500 no Postgres); nas pontas o strip já tira.
    for ruim in ("a\u0000b", "a\nb", "a\tb", "a\rb", "a\x7fb"):
        r = await _put(client, "b001.8", {CAMPO: ruim})
        assert r.status_code == 400, repr(ruim)
        detalhe = r.json()["detail"]
        assert detalhe["code"] == "produto_modelo_fabricante_invalido", repr(ruim)
        assert detalhe["message"] == "O texto não pode ter quebra de linha nem tabulação.", repr(ruim)
        assert await _guardado(db, "b001.8") == "DT-LG014 B", repr(ruim)
    r = await _put(client, "b001.8", {CAMPO: "\n DT-LG014 C\t"})
    assert r.status_code == 200, r.text
    assert r.json()[CAMPO] == "DT-LG014 C"
    assert (await _put(client, "b001.8", {CAMPO: "DT-LG014 B"})).status_code == 200
    # A recusa também não grava o outro campo do mesmo PUT.
    r = await _put(client, "b001.8", {CAMPO: 5, "cor_id": str(cena.branca.id)})
    assert r.status_code == 400
    regra = await db.get(ProdutoRegra, "b001.8", populate_existing=True)
    assert regra.cor_id is None


async def test_texto_livre_guarda_como_digitado_e_pode_repetir(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    texto = 'Modelo "X" <b> & 1/2 — ç'
    for sku in ("z2826", "dg115.ci"):
        r = await _put(client, sku, {CAMPO: texto})
        assert r.status_code == 200, r.text
        assert r.json()[CAMPO] == texto
    assert await _guardado(db, "z2826") == texto
    assert await _guardado(db, "dg115") == texto


async def test_codigo_sem_registro_grava_e_apaga_como_a_cor(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    # Apagar o que não existe não cria registro (como a Cor).
    r = await _put(client, "z2826", {CAMPO: None})
    assert r.status_code == 200 and r.json()[CAMPO] is None
    assert await db.get(ProdutoRegra, "z2826") is None
    r = await _put(client, "z2826", {CAMPO: ""})
    assert r.status_code == 200
    assert await db.get(ProdutoRegra, "z2826") is None
    # O primeiro valor cria; apagar deixa a coluna vazia (o registro fica, como a Cor).
    assert (await _put(client, "z2826", {CAMPO: "C3"})).status_code == 200
    assert await _guardado(db, "z2826") == "C3"
    assert (await _put(client, "z2826", {CAMPO: None})).status_code == 200
    regra = await db.get(ProdutoRegra, "z2826", populate_existing=True)
    assert regra is not None and regra.produto_modelo_fabricante is None


async def test_put_sem_a_chave_nao_muda_e_a_cor_nao_mexe_no_campo(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    assert (await _put(client, "b001.8", {CAMPO: "DT-LG014 B"})).status_code == 200
    # PUT da Cor (sem a chave): o campo fica (ausente não é null).
    r = await _put(client, "b001.8", {"cor_id": str(cena.branca.id)})
    assert r.status_code == 200, r.text
    assert r.json()[CAMPO] == "DT-LG014 B" and r.json()["cor"] == "Branca"
    assert await _guardado(db, "b001.8") == "DT-LG014 B"
    # E o contrário: o campo não mexe na Cor nem nos outros.
    assert (await _put(client, "b001.8", {"margem_min": 0.1, "modelo": "M2"})).status_code == 200
    r = await _put(client, "b001.8", {CAMPO: "Outro"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d[CAMPO], d["cor"], d["margem_min"], d["modelo"]) == ("Outro", "Branca", 0.1, "M2")
    # Apagar o campo também não mexe nos outros.
    d = (await _put(client, "b001.8", {CAMPO: None})).json()
    assert (d[CAMPO], d["cor"], d["margem_min"], d["modelo"]) == (None, "Branca", 0.1, "M2")
    # Vale a última gravação.
    for v in ("A", "B", "C"):
        assert (await _put(client, "b001.8", {CAMPO: v})).status_code == 200
    assert (await _get(client, "b001.8"))[CAMPO] == "C"


async def test_vale_pelo_codigo_sem_a_tag_e_o_kit_tem_o_seu(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    r = await _put(client, "dg115.ci", {CAMPO: "C3 16.128"})
    assert r.status_code == 200 and r.json()["sku_base"] == "dg115"
    assert (await _get(client, "dg115.sp"))[CAMPO] == "C3 16.128"
    assert (await _get(client, "DG115.RA"))[CAMPO] == "C3 16.128"
    # O kit tem valor próprio: não herda das peças nem passa para elas.
    assert (await _put(client, "dg019.ra", {CAMPO: "Peça"})).status_code == 200
    assert (await _get(client, "dg019.ra+a020.ra"))[CAMPO] is None
    r = await _put(client, "dg019.sp+a020.sp", {CAMPO: "Kit"})
    assert r.status_code == 200 and r.json()["sku_base"] == "dg019+a020"
    assert (await _get(client, "dg019.ra+a020.ra"))[CAMPO] == "Kit"
    assert (await _get(client, "dg019.sp"))[CAMPO] == "Peça"
    assert (await _get(client, "a020.sp"))[CAMPO] is None
    assert await _guardado(db, "dg019") == "Peça"
    assert await _guardado(db, "dg019+a020") == "Kit"


async def test_so_o_administrador_grava_e_quem_ve_le(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    assert (await _put(client, "b001.8", {CAMPO: "DT-LG014 B"})).status_code == 200
    auth_as(cena.leitor)
    d = await _get(client, "b001.8")
    assert d[CAMPO] == "DT-LG014 B" and d["pode_editar"] is False
    assert (await _put(client, "b001.8", {CAMPO: "outro"})).status_code == 403
    assert (await _put(client, "b001.8", {CAMPO: None})).status_code == 403
    assert (await _put(client, "z2826", {CAMPO: "C3"})).status_code == 403
    assert await _guardado(db, "b001.8") == "DT-LG014 B"
    assert await db.get(ProdutoRegra, "z2826") is None


async def test_lista_nao_ganha_o_campo_e_china_igual(client, auth_as, cena):
    auth_as(cena.admin)
    assert (await _put(client, "b001.8", {CAMPO: "DT-LG014 B"})).status_code == 200
    r = await client.post(f"{ROTA}/lista", json={"produtos": [{"sku": "b001.8"}, {"sku": "z2826"}]})
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    for sku in ("b001.8", "z2826"):
        assert CAMPO not in p[sku], sku
        assert not any("fabricante" in k for k in p[sku]), sku
    assert p["b001.8"]["china"] == (await _get(client, "b001.8"))["china"]
    assert p["b001.8"]["china"]["modelo"] == "DT-LG014"


async def test_chave_parecida_continua_recusada(client, auth_as, cena, db: AsyncSession):
    auth_as(cena.admin)
    for chave in ("modelo_fabricante", "produto_modelo_fabricante_id", "Produto modelo fabricante"):
        r = await _put(client, "z2826", {chave: "x"})
        assert r.status_code == 400, chave
        assert r.json()["detail"]["code"] == "campo_desconhecido", chave
    assert await db.get(ProdutoRegra, "z2826") is None


async def test_historico_mostra_produto_modelo_fabricante(client, db: AsyncSession, cena):
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    assert (await _put(client, "b001.8", {CAMPO: " DT-LG014 B "})).status_code == 200
    assert (await _put(client, "b001.8", {CAMPO: ""})).status_code == 200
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
    assert mudou == {
        "campo": CAMPO,
        "nome": "Produto modelo fabricante",
        "antes": "DT-LG014 B",
        "depois": "—",
    }
    assert alteracoes[1].rotulo == "b001.8"
    assert nomes.nome_campo(CAMPO) == "Produto modelo fabricante"


# ================================================================ migration 0546


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0546", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0546_depois_da_0545_e_uma_ponta_so():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0546_produto_modelo_fabricante",
        "0545_produto_copias",
    )
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    # Uma ponta só: com duas, o `alembic upgrade head` do deploy recusa.
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    assert mod.TAMANHO == modelo_regras.PRODUTO_MODELO_FABRICANTE_MAX == 60


async def _coluna(db: AsyncSession, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT column_name, data_type, character_maximum_length, is_nullable, "
                    "column_default FROM information_schema.columns WHERE table_schema = :s "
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


async def test_migration_0546_sobe_igual_ao_modelo_vazia_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0546"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".produto_regras'
            f' (LIKE "{modelo}".produto_regras INCLUDING ALL)'
        )
    )
    await db.execute(text(f'ALTER TABLE "{rascunho}".produto_regras DROP COLUMN {CAMPO}'))
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".produto_regras (sku_base, duimp_padrao, modelo)'
            " VALUES ('b001.8', 'x', 'M2')"
        )
    )
    await db.commit()
    mod.SCHEMA = rascunho
    tabela = f'"{rascunho}".produto_regras'
    try:
        assert await _coluna(db, rascunho) == []
        await _passo(db, mod, "upgrade")
        feito = await _coluna(db, rascunho)
        assert feito == [(CAMPO, "character varying", 60, "YES", None)]
        assert feito == await _coluna(db, modelo)
        # Sem carga: a linha de antes fica com o campo vazio e o resto igual.
        assert (
            await db.execute(text(f"SELECT sku_base, duimp_padrao, modelo, {CAMPO} FROM {tabela}"))
        ).all() == [("b001.8", "x", "M2", None)]
        await db.execute(text(f"UPDATE {tabela} SET {CAMPO} = :v"), {"v": "z" * 60})
        await db.commit()
        with pytest.raises(Exception, match="too long"):
            await db.execute(text(f"UPDATE {tabela} SET {CAMPO} = :v"), {"v": "z" * 61})
        await db.rollback()
        await _passo(db, mod, "downgrade")
        assert await _coluna(db, rascunho) == []
        assert (
            await db.execute(text(f"SELECT sku_base, duimp_padrao, modelo FROM {tabela}"))
        ).all() == [("b001.8", "x", "M2")]
        await _passo(db, mod, "upgrade")
        assert await _coluna(db, rascunho) == feito
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
