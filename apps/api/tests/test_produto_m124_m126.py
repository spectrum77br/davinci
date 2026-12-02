"""M-124, M-126 e M-128 (28/11/2026): o servidor do cadastro e da lista do Produtos 2.

- M-124: as medidas do ANÚNCIO (`produto_regras.comprimento_anuncio_cm`, `largura_anuncio_cm`,
  `altura_anuncio_cm`, `peso_anuncio_kg`, migration 0523). Vazias em todos; GET/PUT
  /api/produto-regras/{sku} pelo código sem a tag (dg019.ra = dg019.sp); só administrador grava;
  vírgula, maior ou igual a zero, vazio apaga, texto que não é número não grava; o Histórico mostra
  "Comprimento anúncio (cm)"; desde a M-228 (02/12/2026) a lista devolve o Anúncio, como o GET
  (vazio = None), para as colunas e os filtros do Layout. Migration: sobe igual ao
  modelo, não mexe no que já existe, desce e sobe de novo.
- M-126: os quadros "Fotos medidas" e "Fotos salvado" POR PRODUTO (`produto_midias`, migration
  0524) e as rotas /api/produto-midias: funcionam em produto sem linha na Tabela de Preços; a
  pasta nasce no MEGA no 1º envio em "/Produtos 2/Fotos por produto/<sku_base>/<quadro>"; mesmos
  tipos, limite e permissão do quadro Fotos; os quadros Fotos e Embalagem não mudam; a pasta nova
  não aparece no seletor de pastas da Tabela de Preços.
- M-128: a lista devolve `videos_count` (os outros campos ficam como estavam).
O MEGA é o FALSO de tests/test_pricing_mega_embalagens.py (o sidecar real por cima de uma árvore
em memória). Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import uuid
from decimal import Decimal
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
from app.historico import sql as historico_sql
from app.models import (
    Base,
    HistoricoAlteracao,
    PricingProduct,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoMidia,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.models.produto_regras import MEDIDAS_ANUNCIO
from app.routers.pricing_mega import _pastas_folha
from app.security.jwt import issue_session_token
from tests.conftest import TEST_SCHEMA
from tests.test_pricing_mega_embalagens import SIDECAR, MegaFalso
from tests.test_pricing_mega_embalagens import mega as mega  # noqa: F401 — a fixture
from tests.test_pricing_mega_videos import VideoFalso

pytestmark = pytest.mark.asyncio

REGRAS = "/api/produto-regras"
MIDIAS = "/api/produto-midias"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
PERM_FULL = {"tabela_precos_produtos": {"view": True, "edit": True, "delete": True}}
PERM_VIEW = {"tabela_precos_produtos": {"view": True, "edit": False, "delete": False}}
MEDIDAS = tuple(MEDIDAS_ANUNCIO)
PASTA_Z0400 = "/Produtos 2/Fotos por produto/z0400"


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """A lista "Tag de envio" (a chave sku_base), um segmento para as linhas da Tabela de Preços,
    um administrador, quem edita a Tabela de Preços (sem ser administrador) e quem só vê. A
    tabela das variantes (a margem herdada do GET) vazia, como nos testes da Cor."""
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    raiz = Segment(name="Celular", slug="celular", sort_order=0)
    db.add_all([tag, raiz])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    regular = Segment(name="Regular", slug="regular", parent_id=raiz.id, sort_order=0)
    db.add(regular)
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
    yield SimpleNamespace(
        admin=await make_user(role=UserRole.ADMIN),
        editor=await make_user(permissions=PERM_FULL),
        leitor=await make_user(permissions=PERM_VIEW),
        regular=regular,
    )


async def _put(client: AsyncClient, sku: str, **corpo):
    return await client.put(f"{REGRAS}/{sku}", json=corpo)


# ================================================================ M-124: medidas do anúncio


async def test_m124_anuncio_nasce_vazio_e_grava_pelo_codigo_sem_a_tag(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    r = await client.get(f"{REGRAS}/b001")
    assert r.status_code == 200, r.text
    assert {c: r.json()[c] for c in MEDIDAS} == dict.fromkeys(MEDIDAS)
    # O exemplo do pedido: "100,00" no Comprimento; o resto fica vazio.
    r = await _put(client, "dg019.ra", comprimento_anuncio_cm="100,00")
    assert r.status_code == 200, r.text
    assert r.json()["comprimento_anuncio_cm"] == 100.0
    assert r.json()["largura_anuncio_cm"] is None
    lido = (await client.get(f"{REGRAS}/dg019.sp")).json()
    assert (lido["sku_base"], lido["comprimento_anuncio_cm"]) == ("dg019", 100.0)
    regra = await db.get(ProdutoRegra, "dg019", populate_existing=True)
    assert regra.comprimento_anuncio_cm == Decimal("100.000")
    assert (regra.margem_min, regra.duimp_padrao, regra.cor_id) == (None, None, None)
    # Vírgula, ponto, milhar com ponto, zero, número do JSON.
    for valor, esperado in (("0,5", 0.5), ("0.5", 0.5), ("1.234,5", 1234.5), (0, 0.0), (12, 12)):
        r = await _put(client, "dg019.ra", peso_anuncio_kg=valor)
        assert r.status_code == 200, (valor, r.text)
        assert r.json()["peso_anuncio_kg"] == esperado, valor
    # Vários de uma vez; só os enviados mudam.
    r = await _put(client, "dg019.ra", largura_anuncio_cm="15", altura_anuncio_cm="8,25")
    assert (r.json()["comprimento_anuncio_cm"], r.json()["largura_anuncio_cm"]) == (100.0, 15.0)
    assert r.json()["altura_anuncio_cm"] == 8.25
    # Em branco apaga (null ou "").
    for vazio in (None, "", "   "):
        r = await _put(client, "dg019.ra", comprimento_anuncio_cm="7")
        r = await _put(client, "dg019.ra", comprimento_anuncio_cm=vazio)
        assert r.status_code == 200 and r.json()["comprimento_anuncio_cm"] is None, vazio
    # Apagar o que não existe não cria linha.
    await _put(client, "x999", comprimento_anuncio_cm="")
    assert await db.get(ProdutoRegra, "x999") is None


@pytest.mark.parametrize(
    ("valor", "trecho"),
    [
        ("abc", "digite um número"),
        ("10 cm", "digite um número"),
        ("1,234.5", "digite um número"),
        ("1,2,3", "digite um número"),
        ("NaN", "digite um número"),
        (True, "digite um número"),
        ([1], "digite um número"),
        ("-1", "não pode ser negativo"),
        (-0.5, "não pode ser negativo"),
        ("1,2345", "no máximo 3 casas"),
        ("10000000", "o máximo é 9.999.999"),
    ],
)
async def test_m124_texto_que_nao_e_numero_nao_grava(client, auth_as, cena, db, valor, trecho):
    auth_as(cena.admin)
    await _put(client, "dg019.ra", comprimento_anuncio_cm="20")
    r = await _put(client, "dg019.sp", comprimento_anuncio_cm=valor)
    assert r.status_code == 400, r.text
    assert r.json()["detail"]["code"] == "medida_invalida"
    assert r.json()["detail"]["message"].startswith("Comprimento anúncio (cm): ")
    assert trecho in r.json()["detail"]["message"]
    regra = await db.get(ProdutoRegra, "dg019", populate_existing=True)
    assert regra.comprimento_anuncio_cm == Decimal("20.000")


async def test_m124_so_administrador_grava_e_quem_ve_le(client, auth_as, cena, db):
    auth_as(cena.admin)
    await _put(client, "dg019.ra", peso_anuncio_kg="0,5")
    for quem in (cena.editor, cena.leitor):
        auth_as(quem)
        r = await client.get(f"{REGRAS}/dg019.sp")
        assert r.status_code == 200 and r.json()["peso_anuncio_kg"] == 0.5
        assert r.json()["pode_editar"] is False
        assert (await _put(client, "dg019.sp", peso_anuncio_kg="9")).status_code == 403
    regra = await db.get(ProdutoRegra, "dg019", populate_existing=True)
    assert regra.peso_anuncio_kg == Decimal("0.500")


async def test_m124_historico_mostra_o_nome_claro(client, db: AsyncSession, cena):
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    assert (await _put(client, "b001.ci", comprimento_anuncio_cm="100,00")).status_code == 200
    assert (await _put(client, "b001.sp", comprimento_anuncio_cm="")).status_code == 200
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
    mudou = next(
        c for c in leitura.campos(alteracoes[1], fk) if c["campo"] == "comprimento_anuncio_cm"
    )
    assert mudou["nome"] == "Comprimento anúncio (cm)"
    assert mudou == {
        "campo": "comprimento_anuncio_cm",
        "nome": "Comprimento anúncio (cm)",
        "antes": "100",
        "depois": "—",
    }
    assert alteracoes[1].rotulo == "b001"
    assert (
        {c: nomes.nome_campo(c) for c in MEDIDAS}
        == MEDIDAS_ANUNCIO
        == {
            "comprimento_anuncio_cm": "Comprimento anúncio (cm)",
            "largura_anuncio_cm": "Largura anúncio (cm)",
            "altura_anuncio_cm": "Altura anúncio (cm)",
            "peso_anuncio_kg": "Peso anúncio (kg)",
        }
    )


async def test_m124_m128_m228_lista_traz_o_anuncio_e_os_videos(
    client, auth_as, cena, db: AsyncSession
):
    """Item 8 da M-124 dizia que nada lia o Anúncio; a M-228 (02/12/2026) passou a lista a
    trazê-lo, como o GET de um produto (vazio = None). M-128: a lista traz os vídeos da pasta da
    linha; sem linha, None."""
    auth_as(cena.admin)
    await _put(client, "dg115.ci", comprimento_anuncio_cm="100")
    linha = PricingProduct(
        user_id=cena.admin.id,
        sku="dg115",
        name="A17",
        segment_id=cena.regular.id,
        fotos_path="/C/A17",
        fotos_count=3,
        videos_count=4,
        embalagens_count=0,
    )
    db.add(linha)
    await db.commit()
    itens = [{"sku": "dg115.ci", "linha": str(linha.id)}, {"sku": "z2823"}]
    r = await client.post(f"{REGRAS}/lista", json={"produtos": itens})
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    assert {c: p["dg115.ci"][c] for c in MEDIDAS} == {
        "comprimento_anuncio_cm": 100.0,
        "largura_anuncio_cm": None,
        "altura_anuncio_cm": None,
        "peso_anuncio_kg": None,
    }
    assert all(p["z2823"][c] is None for c in MEDIDAS)
    assert (p["dg115.ci"]["fotos_count"], p["dg115.ci"]["videos_count"]) == (3, 4)
    assert p["dg115.ci"]["foto"] is True and p["dg115.ci"]["embalagens_count"] == 0
    assert (p["z2823"]["fotos_count"], p["z2823"]["videos_count"]) == (None, None)


# ---------------------------------------------------------------- migration 0523

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _carregar(arquivo: str, nome: str):
    spec = importlib.util.spec_from_file_location(nome, _VERSOES / arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _estrutura(db: AsyncSession, schema: str, tabela: str, filtro: str = "") -> dict:
    """Colunas, restrições e índices da tabela (só os que têm `filtro` no nome), sem o schema."""

    def limpo(s: str | None) -> str | None:
        return s.replace(f'"{schema}".', "").replace(f"{schema}.", "") if s else s

    p = {"s": schema, "t": tabela, "f": f"%{filtro}%"}
    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, numeric_precision, numeric_scale, is_nullable,"
                " column_default, is_generated, generation_expression"
                " FROM information_schema.columns WHERE table_schema = :s AND table_name = :t"
                " AND column_name LIKE :f ORDER BY ordinal_position"
            ),
            p,
        )
    ).all()
    restricoes = (
        await db.execute(
            text(
                "SELECT co.conname, pg_get_constraintdef(co.oid) FROM pg_constraint co "
                "JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = :t AND co.conname LIKE :f "
                "ORDER BY co.conname"
            ),
            p,
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s "
                "AND tablename = :t AND indexname LIKE :f ORDER BY indexname"
            ),
            p,
        )
    ).all()
    return {
        "colunas": [tuple(r) for r in colunas],
        "restricoes": [(r[0], limpo(r[1])) for r in restricoes],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


async def _passo(db: AsyncSession, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def test_migration_0523_acrescenta_as_quatro_colunas_vazias_igual_ao_modelo_e_desce(
    db: AsyncSession,
):
    mod = _carregar("0523_produto_medidas_anuncio.py", "migration_0523")
    assert (mod.revision, mod.down_revision) == (
        "0523_produto_medidas_anuncio",
        "0522_produto_condicao",
    )
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    raiz = Path(__file__).resolve().parent.parent
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    assert len(roteiro.get_heads()) == 1, roteiro.get_heads()

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0523"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # O que a 0523 encontra na produção: produto_regras sem as colunas novas, com valores.
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".produto_regras'
            f' (LIKE "{modelo}".produto_regras INCLUDING ALL)'
        )
    )
    for c in MEDIDAS:
        await db.execute(text(f'ALTER TABLE "{rascunho}".produto_regras DROP COLUMN {c}'))
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".produto_regras (sku_base, margem_min, duimp_padrao) '
            "VALUES ('dg115', 0.12, 'texto'), ('b001', NULL, NULL)"
        )
    )
    await db.commit()
    linhas = (
        f'SELECT sku_base, margem_min::text, duimp_padrao, cor_id FROM "{rascunho}".produto_regras'
        " ORDER BY sku_base"
    )
    antes = (await db.execute(text(linhas))).all()
    mod.SCHEMA = rascunho
    try:
        await _passo(db, mod, "upgrade")
        feito = await _estrutura(db, rascunho, "produto_regras", "_anuncio_")
        assert len(feito["colunas"]) == 4 and len(feito["restricoes"]) == 4
        assert feito == await _estrutura(db, modelo, "produto_regras", "_anuncio_")
        # Nada copiado: as quatro nascem vazias; o resto da linha não muda.
        assert (await db.execute(text(linhas))).all() == antes
        vazias = (
            await db.execute(
                text(
                    "SELECT count(*) FROM "
                    f'"{rascunho}".produto_regras WHERE '
                    + " OR ".join(f"{c} IS NOT NULL" for c in MEDIDAS)
                )
            )
        ).scalar_one()
        assert vazias == 0
        with pytest.raises(Exception, match="ck_produto_regras_peso_anuncio_kg"):
            await db.execute(
                text(
                    f'UPDATE "{rascunho}".produto_regras SET peso_anuncio_kg = -1 '
                    "WHERE sku_base = 'b001'"
                )
            )
        await db.rollback()
        await db.execute(
            text(
                f'UPDATE "{rascunho}".produto_regras SET comprimento_anuncio_cm = 100 '
                "WHERE sku_base = 'b001'"
            )
        )
        await db.commit()
        # Desce: as colunas saem; o resto da linha fica.
        await _passo(db, mod, "downgrade")
        assert await _estrutura(db, rascunho, "produto_regras", "_anuncio_") == {
            "colunas": [],
            "restricoes": [],
            "indices": [],
        }
        assert (await db.execute(text(linhas))).all() == antes
        await _passo(db, mod, "upgrade")
        assert await _estrutura(db, rascunho, "produto_regras", "_anuncio_") == feito
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


async def test_migration_0524_cria_a_tabela_vazia_igual_ao_modelo_e_desce(db: AsyncSession):
    mod = _carregar("0524_produto_midias.py", "migration_0524")
    assert (mod.revision, mod.down_revision) == (
        "0524_produto_midias",
        "0523_produto_medidas_anuncio",
    )
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0524"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".users (id uuid PRIMARY KEY)'))
    for comando in historico_sql.funcoes(rascunho):
        await db.execute(text(comando))
    await db.commit()
    mod.SCHEMA = rascunho
    try:
        await _passo(db, mod, "upgrade")
        feito = await _estrutura(db, rascunho, "produto_midias")
        assert feito["colunas"], "a tabela nasceu"
        assert feito == await _estrutura(db, modelo, "produto_midias")
        gatilho = (
            await db.execute(
                text(
                    "SELECT count(*) FROM pg_trigger WHERE tgname = 'historico_captura' "
                    f"AND tgrelid = '\"{rascunho}\".produto_midias'::regclass"
                )
            )
        ).scalar_one()
        assert gatilho == 1
        tabela = f'"{rascunho}".produto_midias'
        assert (await db.execute(text(f"SELECT count(*) FROM {tabela}"))).scalar_one() == 0
        await db.execute(
            text(
                f"INSERT INTO {tabela} (sku_base, quadro, pasta_mega)"
                " VALUES ('z0400', 'salvado', '/p')"
            )
        )
        await db.commit()
        for ruim, restricao in (
            ("('z0400', 'fotos')", "ck_produto_midias_quadro"),
            ("('Z0400', 'medidas')", "ck_produto_midias_sku_base"),
            ("('z0400', 'salvado')", "pk_produto_midias"),
        ):
            with pytest.raises(Exception, match=restricao):
                await db.execute(text(f"INSERT INTO {tabela} (sku_base, quadro) VALUES {ruim}"))
            await db.rollback()
        await _passo(db, mod, "downgrade")
        assert await _estrutura(db, rascunho, "produto_midias") == {
            "colunas": [],
            "restricoes": [],
            "indices": [],
        }
        await _passo(db, mod, "upgrade")
        assert await _estrutura(db, rascunho, "produto_midias") == feito
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ================================================================ M-126: Fotos medidas / salvado


@pytest.fixture
def mega2(mega: MegaFalso, monkeypatch) -> MegaFalso:  # noqa: F811 — a fixture importada
    """O MEGA falso também para as rotas novas (o envio e a contagem passam pelo serviço; os bytes
    e o vídeo pelas mesmas funções da linha, em routers/pricing_mega)."""
    monkeypatch.setattr("app.services.produto_midias.sidecar_request", mega.request)
    return mega


def _arquivos(*nomes: str) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("files", (n, b"conteudo-" + n.encode(), "application/octet-stream")) for n in nomes]


async def test_m126_dois_quadros_nascem_vazios_em_produto_sem_linha(
    client, auth_as, cena, mega2: MegaFalso
):
    """z0400 não tem linha na Tabela de Preços: os dois quadros aparecem com "+ Adicionar"."""
    auth_as(cena.editor)
    r = await client.get(f"{MIDIAS}/z0400")
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["sku_base"], corpo["pode_editar"]) == ("z0400", True)
    assert list(corpo["quadros"]) == ["medidas", "salvado"]
    for quadro, titulo in (("medidas", "Fotos medidas"), ("salvado", "Fotos salvado")):
        q = corpo["quadros"][quadro]
        assert q == {
            "quadro": quadro,
            "titulo": titulo,
            "sku_base": "z0400",
            "fotos_path": None,
            "fotos_url": None,
            "fotos_count": None,
            "videos_count": None,
            "midias_contadas_em": None,
            "pasta_destino": f"{PASTA_Z0400}/{titulo}",
        }
    um = (await client.get(f"{MIDIAS}/z0400/salvado")).json()
    assert (um["sku"], um["titulo"], um["pode_editar"]) == ("z0400", "Fotos salvado", True)
    assert (await client.get(f"{MIDIAS}/z0400/salvado/midias")).json() == {
        "pasta": None,
        "url": None,
        "arquivos": [],
    }
    # Quem só vê lê (com pode_editar False) e não envia.
    auth_as(cena.leitor)
    assert (await client.get(f"{MIDIAS}/z0400")).json()["pode_editar"] is False
    r = await client.post(f"{MIDIAS}/z0400/salvado/upload", files=_arquivos("a.jpg"))
    assert r.status_code == 403
    assert mega2.chamadas == []
    assert (await client.get(f"{MIDIAS}/z0400/fotos")).status_code == 422
    assert (await client.get(f"{MIDIAS}/.ra")).status_code == 400
    assert (await client.get(f"{MIDIAS}/a*b")).json()["detail"]["code"] == "sku_invalido"


async def test_m126_enviar_2_fotos_no_salvado_mostra_2_fotos_e_vale_para_as_outras_tags(
    client, auth_as, cena, db: AsyncSession, mega2: MegaFalso
):
    """O exemplo do pedido: 2 fotos em "Fotos salvado" do z0400 → "2 fotos". dg115.ci e dg115.sp
    dividem as mesmas fotos."""
    auth_as(cena.editor)
    r = await client.post(
        f"{MIDIAS}/z0400/salvado/upload", files=_arquivos("frente.jpg", "verso.png")
    )
    assert r.status_code == 200, r.text
    b = r.json()
    pasta = f"{PASTA_Z0400}/Fotos salvado"
    assert (b["uploaded"], b["fotos_path"], b["fotos_count"], b["videos_count"]) == (
        2,
        pasta,
        2,
        0,
    )
    assert b["fotos_url"].startswith("https://mega.nz/folder/") and b["midias_contadas_em"]
    assert {f"{pasta}/frente.jpg", f"{pasta}/verso.png"} <= set(mega2.arquivos)
    row = await db.get(ProdutoMidia, ("z0400", "salvado"), populate_existing=True)
    assert (row.pasta_mega, row.fotos_count, row.atualizado_por) == (pasta, 2, cena.editor.id)
    dois = (await client.get(f"{MIDIAS}/z0400")).json()["quadros"]
    assert dois["salvado"]["fotos_count"] == 2
    assert dois["medidas"]["fotos_path"] is None, "o outro quadro continua vazio"
    # Segundo envio, com vídeo, vai para a MESMA pasta e soma.
    r = await client.post(f"{MIDIAS}/z0400/salvado/upload", files=_arquivos("clip.mp4"))
    assert (r.json()["fotos_count"], r.json()["videos_count"]) == (2, 1)
    assert r.json()["fotos_path"] == pasta
    # Pelo código sem a tag.
    r = await client.post(f"{MIDIAS}/dg115.ci/medidas/upload", files=_arquivos("regua.jpg"))
    assert r.json()["fotos_path"] == "/Produtos 2/Fotos por produto/dg115/Fotos medidas"
    outra = (await client.get(f"{MIDIAS}/dg115.sp")).json()["quadros"]["medidas"]
    assert (outra["sku_base"], outra["fotos_count"]) == ("dg115", 1)


async def test_m126_mesmos_tipos_e_limite_do_quadro_fotos(client, auth_as, cena, mega2: MegaFalso):
    auth_as(cena.editor)
    r = await client.post(
        f"{MIDIAS}/z0400/medidas/upload", files=_arquivos("ok.jpg", "arte.pdf", "x.zip")
    )
    assert r.status_code == 400
    assert r.json()["detail"] == {"code": "tipo_nao_aceito", "arquivos": ["arte.pdf", "x.zip"]}
    nomes_61 = [f"f{i}.jpg" for i in range(61)]
    r = await client.post(f"{MIDIAS}/z0400/medidas/upload", files=_arquivos(*nomes_61))
    assert r.status_code == 400 and r.json()["detail"]["code"] == "too_many_files"
    assert ("POST", "/upload") not in mega2.chamadas, "nada subiu"


async def test_m126_lista_baixa_toca_e_reconta_a_pasta_do_quadro(
    client, auth_as, cena, mega2: MegaFalso, monkeypatch
):
    auth_as(cena.editor)
    await client.post(f"{MIDIAS}/z0400/medidas/upload", files=_arquivos("regua.jpg", "trena.mp4"))
    pasta = f"{PASTA_Z0400}/Fotos medidas"
    fotos = (await client.get(f"{MIDIAS}/z0400/medidas/midias?tipo=fotos")).json()
    assert fotos["pasta"] == pasta and fotos["url"].startswith("https://mega.nz/")
    assert fotos["arquivos"] == [{"nome": "regua.jpg", "ext": "jpg", "imagem": True}]
    videos = (await client.get(f"{MIDIAS}/z0400/medidas/midias?tipo=videos")).json()
    assert [a["nome"] for a in videos["arquivos"]] == ["trena.mp4"]
    # Os bytes (miniatura) saem pela mesma função da linha.
    r = await client.get(f"{MIDIAS}/z0400/medidas/midias/arquivo?nome=regua.jpg&miniatura=1")
    assert r.status_code == 200 and r.content == b"MINI:conteudo-regua.jpg"
    assert r.headers["content-type"] == "image/jpeg"
    for ruim in ("../x.jpg", "*.jpg", "/abs.jpg", "sem_extensao"):
        r = await client.get(f"{MIDIAS}/z0400/medidas/midias/arquivo", params={"nome": ruim})
        assert r.status_code == 400, ruim
    r = await client.get(f"{MIDIAS}/z0400/salvado/midias/arquivo?nome=a.jpg")
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "sem_pasta")
    # O vídeo, pelo mesmo repasse da linha.
    video = VideoFalso(mega2)
    monkeypatch.setattr("app.routers.pricing_mega.sidecar_stream_repasse", video)
    r = await client.get(f"{MIDIAS}/z0400/medidas/midias/video?nome=trena.mp4")
    assert r.status_code == 200 and r.content == b"MP4:conteudo-trena.mp4"
    assert video.pedidos[0][0] == f"{pasta}/trena.mp4"
    r = await client.get(f"{MIDIAS}/z0400/medidas/midias/video?nome=regua.jpg")
    assert r.status_code == 400
    # Arquivo posto direto no MEGA: o Recontar acha.
    mega2.arquivo(f"{pasta}/outra.jpg")
    r = await client.post(f"{MIDIAS}/z0400/medidas/recontar")
    assert r.status_code == 200 and r.json()["fotos_count"] == 2
    r = await client.post(f"{MIDIAS}/z0400/salvado/recontar")
    assert (r.status_code, r.json()["detail"]["code"]) == (400, "sem_pasta")


async def test_m126_nao_mexe_nos_quadros_fotos_e_embalagem_nem_no_seletor_de_pastas(
    client, auth_as, cena, db: AsyncSession, mega2: MegaFalso
):
    """Fotos e Embalagem continuam na linha (as mesmas colunas e pastas); a pasta dos quadros
    novos não vira pasta de produto da Tabela de Preços."""
    mega2.arquivo("/Celular/A17/frente.jpg")
    linha = PricingProduct(
        user_id=cena.admin.id,
        sku="dg115",
        name="A17",
        segment_id=cena.regular.id,
        fotos_path="/Celular/A17",
        fotos_url="https://mega.nz/folder/antigo",
        fotos_count=1,
        videos_count=0,
    )
    db.add(linha)
    await db.commit()
    auth_as(cena.editor)
    await client.post(f"{MIDIAS}/dg115.ci/medidas/upload", files=_arquivos("regua.jpg"))
    await client.post(f"{MIDIAS}/dg115.ci/salvado/upload", files=_arquivos("caixa.jpg"))
    depois = (
        await db.execute(
            select(PricingProduct)
            .where(PricingProduct.id == linha.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert (depois.fotos_path, depois.fotos_url, depois.fotos_count) == (
        "/Celular/A17",
        "https://mega.nz/folder/antigo",
        1,
    )
    assert (depois.embalagens_path, depois.embalagens_count) == (None, None)
    assert (
        set(mega2.arquivos)
        - {
            "/Celular/A17/frente.jpg",
            "/Produtos 2/Fotos por produto/dg115/Fotos medidas/regua.jpg",
            "/Produtos 2/Fotos por produto/dg115/Fotos salvado/caixa.jpg",
        }
        == set()
    )
    pastas = [p["path"] for p in _pastas_folha(SIDECAR.folders("/", 2, 0, None))]
    assert pastas == ["/Celular/A17"]
    r = await client.get(f"/api/pricing/mega/products/{linha.id}")
    assert r.status_code == 200 and r.json()["fotos_path"] == "/Celular/A17"


async def test_m126_historico_do_envio(client, db: AsyncSession, cena, mega2: MegaFalso):
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    r = await client.post(f"{MIDIAS}/z0400/salvado/upload", files=_arquivos("a.jpg", "b.jpg"))
    assert r.status_code == 200, r.text
    alteracoes = (
        (
            await db.execute(
                select(HistoricoAlteracao).where(HistoricoAlteracao.tabela == "produto_midias")
            )
        )
        .scalars()
        .all()
    )
    assert alteracoes and alteracoes[0].rotulo == "z0400"
    assert nomes.nome_tabela("produto_midias") == "Fotos medidas / Fotos salvado (Produtos 2)"
    assert nomes.nome_campo("pasta_mega") == "Pasta no MEGA"
    assert nomes.tela_da_api(f"{MIDIAS}/z0400/salvado/upload") == (
        "Produtos 2 › Cadastro do produto"
    )


async def test_m126_sidecar_fora_do_ar_nao_grava(
    client, auth_as, cena, db: AsyncSession, mega2: MegaFalso
):
    auth_as(cena.editor)
    mega2.fora_do_ar = True
    r = await client.post(f"{MIDIAS}/z0400/medidas/upload", files=_arquivos("a.jpg"))
    assert r.status_code == 503
    assert await db.get(ProdutoMidia, ("z0400", "medidas")) is None


async def test_m126_id_unico_de_produto_sem_tag_no_cadastro(client, auth_as, cena):
    """Código com peça que é só a tag não é chave (o mesmo do /api/produto-regras)."""
    auth_as(cena.admin)
    assert (await client.get(f"{MIDIAS}/{uuid.uuid4().hex[:6]}.sp")).status_code == 200
    assert (await client.get(f"{MIDIAS}/a++b")).status_code == 400
