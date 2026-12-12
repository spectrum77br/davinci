"""M-756 (Prévia 144, 11/12/2026) — Cadastros › Contas › Plataforma: routers/plataformas.py,
services/plataformas.py, models/plataforma.py e a migration 0617.

Cobre:
- GET /api/plataformas para todo usuário logado (sem permissão nenhuma), na ordem do cadastro; sem
  linha no cadastro (ou com a leitura falhando), as 11 de reserva;
- incluir (só administrador): código gerado do nome (minúsculo, sem acento nem espaço), no fim da
  ordem; nome repetido sem olhar maiúsculas, código repetido e o apelido "mercadolivre" recusados;
  o código novo passa a valer nos enums do banco (conta de Empresas e conta de preço gravam e leem);
- renomear (o código não muda), mudar a ordem (subir/descer, nas pontas nada muda);
- excluir: bloqueado com conta, empresa, número de celular ou pedido (a mensagem diz quais); sem
  uso sai; o excluir vários pelas mesmas travas;
- quem não é administrador não inclui, renomeia, move nem exclui;
- nome_da_plataforma / ordem_da_plataforma (apelido, fora do cadastro, padrão) e a leitura que não
  estraga a transação de quem chamou;
- a 0617: igual ao model, as 11 com estes nomes e esta ordem, 'site' no pricing_platform, desce.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text

from app.models import (
    Base,
    Cadastro,
    CadastroStore,
    CadastroTipo,
    CodigoPlataforma,
    Company,
    Marketplace,
    Plataforma,
    PricingAccount,
    PricingPlatform,
    Segment,
    Store,
    StoreInfo,
    UserRole,
)
from app.services import plataformas as svc

pytestmark = pytest.mark.asyncio

ROTA = "/api/plataformas"
ONZE = [
    ("ml", "ML"),
    ("shopee", "Shopee"),
    ("amazon", "Amazon"),
    ("aliexpress", "AliExpress"),
    ("temu", "Temu"),
    ("tiktok", "TikTok"),
    ("shein", "Shein"),
    ("magalu", "Magalu"),
    ("carrefour", "Carrefour"),
    ("netshoes", "Netshoes"),
    ("site", "Site"),
]


@pytest.fixture(autouse=True)
def _sem_leitura_guardada(monkeypatch):
    # Cada teste começa sem "a última leitura" de outro.
    monkeypatch.setattr(svc, "_ultima", None)


@pytest.fixture
async def cadastro(db):
    """O cadastro como a 0617 semeia."""
    for ordem, (codigo, nome) in enumerate(ONZE, 1):
        db.add(Plataforma(codigo=codigo, nome=nome, ordem=ordem))
    await db.commit()


@pytest.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


def _lista(r):
    return [(p["codigo"], p["nome"], p["ordem"]) for p in r.json()]


async def test_get_para_qualquer_logado_na_ordem_do_cadastro(client, cadastro, make_user, auth_as):
    auth_as(await make_user(permissions={}))
    r = await client.get(ROTA)
    assert r.status_code == 200
    assert _lista(r) == [(c, n, i) for i, (c, n) in enumerate(ONZE, 1)]
    assert all(p["simbolo"] == "" for p in r.json())


async def test_get_sem_login_recusa(client, cadastro, auth_as):
    auth_as(None)
    assert (await client.get(ROTA)).status_code == 401


async def test_cadastro_vazio_da_a_reserva(client, make_user, auth_as):
    auth_as(await make_user(permissions={}))
    r = await client.get(ROTA)
    assert _lista(r) == [(c, n, i) for i, (c, n) in enumerate(ONZE, 1)]


async def test_incluir_gera_codigo_vai_para_o_fim_e_vale_nos_enums(client, cadastro, admin, db):
    r = await client.post(ROTA, json={"nome": "  Mercado   Pago "})
    assert r.status_code == 201, r.text
    assert r.json() == {"codigo": "mercadopago", "nome": "Mercado Pago", "ordem": 12, "simbolo": ""}
    r = await client.post(ROTA, json={"nome": "Lojão Ação"})
    assert r.json()["codigo"] == "lojaoacao"
    assert _lista(await client.get(ROTA))[-2:] == [
        ("mercadopago", "Mercado Pago", 12),
        ("lojaoacao", "Lojão Ação", 13),
    ]
    # O código novo vale no enum das contas de Empresas e no das contas de preço, e volta como
    # CodigoPlataforma (str com .value), sem derrubar a leitura.
    empresa = Company(razao_social="ACME", apelido="acme")
    db.add(empresa)
    await db.flush()
    db.add(Store(company_id=empresa.id, marketplace="mercadopago"))
    db.add(Store(company_id=empresa.id, marketplace=Marketplace.ML))
    raiz = Segment(name="Celular", slug="celular")
    db.add(raiz)
    await db.flush()
    db.add(
        PricingAccount(user_id=admin.id, name="x", platform="mercadopago", segment_id=raiz.id)
    )
    db.add(
        PricingAccount(user_id=admin.id, name="y", platform=PricingPlatform.ML, segment_id=raiz.id)
    )
    await db.commit()
    db.expire_all()
    lidas = {
        s.marketplace.value: s.marketplace
        for s in (await db.execute(select(Store))).scalars()
    }
    assert lidas["ml"] is Marketplace.ML
    assert isinstance(lidas["mercadopago"], CodigoPlataforma)
    assert lidas["mercadopago"] == "mercadopago" and lidas["mercadopago"].name == "MERCADOPAGO"
    assert (
        await db.execute(select(Store.id).where(Store.marketplace == "mercadopago"))
    ).scalar_one()
    precos = {
        p.platform.value: p.platform for p in (await db.execute(select(PricingAccount))).scalars()
    }
    assert precos["mercadolivre"] is PricingPlatform.ML
    assert isinstance(precos["mercadopago"], CodigoPlataforma)


async def test_incluir_recusa_repetido_apelido_e_vazio(client, cadastro, admin):
    for nome, code in (
        ("shopee", "codigo_repetido"),
        ("ML", "codigo_repetido"),
        ("Mercado Livre", "codigo_repetido"),
        ("   ", "nome_vazio"),
        ("!!!", "nome_sem_codigo"),
        ("x" * 41, "nome_longo"),
    ):
        r = await client.post(ROTA, json={"nome": nome})
        assert r.status_code in (400, 409), (nome, r.text)
        assert r.json()["detail"]["code"] == code, (nome, r.json())
    assert "ml" in (await client.post(ROTA, json={"nome": "Mercado Livre"})).json()["detail"][
        "mensagem"
    ]
    # Nome igual sem olhar maiúsculas, com outro código: recusa pelo nome.
    await client.post(ROTA, json={"nome": "Kwai"})
    await client.patch(f"{ROTA}/kwai", json={"nome": "Loja Kwai"})
    r = await client.post(ROTA, json={"nome": "LOJA kwai"})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] in ("nome_repetido", "codigo_repetido")
    r = await client.post(ROTA, json={"nome": "shein loja"})
    assert r.status_code == 201
    r = await client.patch(f"{ROTA}/sheinloja", json={"nome": "shein"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido"


async def test_renomear_nao_muda_o_codigo(client, cadastro, admin):
    r = await client.patch(f"{ROTA}/ml", json={"nome": "Mercado Livre"})
    assert r.status_code == 200
    assert r.json()["codigo"] == "ml" and r.json()["nome"] == "Mercado Livre"
    assert _lista(await client.get(ROTA))[0] == ("ml", "Mercado Livre", 1)
    assert svc.nome_da_plataforma("mercadolivre") == "Mercado Livre"
    assert (await client.patch(f"{ROTA}/naoexiste", json={"nome": "X"})).status_code == 404


async def test_mover(client, cadastro, admin):
    r = await client.post(f"{ROTA}/shopee/mover", json={"direcao": "subir"})
    assert [p["codigo"] for p in r.json()][:3] == ["shopee", "ml", "amazon"]
    assert [p["ordem"] for p in r.json()] == list(range(1, 12))
    r = await client.post(f"{ROTA}/shopee/mover", json={"direcao": "subir"})
    assert [p["codigo"] for p in r.json()][:2] == ["shopee", "ml"], "na ponta nada muda"
    r = await client.post(f"{ROTA}/site/mover", json={"direcao": "descer"})
    assert r.json()[-1]["codigo"] == "site"
    r = await client.post(f"{ROTA}/netshoes/mover", json={"direcao": "descer"})
    assert [p["codigo"] for p in r.json()][-2:] == ["site", "netshoes"]
    assert (await client.post(f"{ROTA}/ml/mover", json={"direcao": "lado"})).status_code == 422


async def test_excluir_bloqueado_por_conta_empresa_celular_e_pedido(client, cadastro, admin, db):
    for nome in ("Teste A", "Teste B", "Teste C", "Teste D", "Livre"):
        assert (await client.post(ROTA, json={"nome": nome})).status_code == 201
    # Conta (Cadastros › Contas), com espaço e maiúscula como a tela grava às vezes.
    db.add(StoreInfo(user_id=admin.id, platform=" TesteA ", account_name="c1"))
    db.add(StoreInfo(user_id=admin.id, platform="testea", account_name="c2"))
    # Empresa com conta na plataforma e um número de celular ligado a ela.
    empresa = Company(razao_social="ACME", apelido="acme")
    db.add(empresa)
    await db.flush()
    loja = Store(company_id=empresa.id, marketplace="testeb")
    db.add(loja)
    fone = Cadastro(tipo=CadastroTipo.FONE, codigo="11999990000")
    db.add(fone)
    await db.flush()
    db.add(CadastroStore(cadastro_id=fone.id, store_id=loja.id))
    await db.commit()

    r = await client.get(f"{ROTA}/testea/uso")
    assert r.json() == {
        "contas": 2,
        "empresas": 0,
        "celulares": 0,
        "pedidos": 0,
        "bloqueia": True,
        "mensagem": "A plataforma Teste A está em uso em 2 contas: não pode ser excluída.",
    }
    r = await client.delete(f"{ROTA}/testea")
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "plataforma_em_uso"
    r = await client.delete(f"{ROTA}/testeb")
    assert r.json()["detail"]["mensagem"] == (
        "A plataforma Teste B está em uso em 1 empresa e 1 número de celular: não pode ser excluída."
    )
    # As 11 de sempre: o ML com contas.
    db.add(StoreInfo(user_id=admin.id, platform="mercadolivre", account_name="m1"))
    await db.commit()
    assert (await client.delete(f"{ROTA}/ml")).json()["detail"]["contas"] == 1

    r = await client.get(f"{ROTA}/livre/uso")
    assert r.json()["bloqueia"] is False and r.json()["mensagem"] is None
    assert (await client.delete(f"{ROTA}/livre")).status_code == 204
    assert "livre" not in [p["codigo"] for p in (await client.get(ROTA)).json()]

    # Excluir vários: cada um pelas mesmas travas.
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": ["testea", "testec"], "so_conferir": True})
    assert r.json()["detalhes"] == {"testea": "em uso em 2 contas", "testec": "sem uso"}
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": ["testea", "testec", "tested"]})
    corpo = r.json()
    assert corpo["excluidos"] == ["testec", "tested"]
    assert corpo["recusados"] == [
        {
            "id": "testea",
            "nome": "Teste A",
            "motivo": "A plataforma Teste A está em uso em 2 contas: não pode ser excluída.",
        }
    ]
    codigos = [p["codigo"] for p in (await client.get(ROTA)).json()]
    assert "testea" in codigos and "testec" not in codigos and "tested" not in codigos


async def test_uso_conta_pedidos_da_conciliacao(db, cadastro):
    await db.execute(text("SAVEPOINT s"))
    uso = await svc.uso_da_plataforma(db, "shopee")
    assert uso.pedidos == 0 and not uso.em_uso
    assert svc.UsoPlataforma(contas=1, pedidos=40).texto() == "1 conta e 40 pedidos"
    assert svc.UsoPlataforma(contas=3, empresas=2, celulares=1, pedidos=40).texto() == (
        "3 contas, 2 empresas, 1 número de celular e 40 pedidos"
    )


async def test_so_administrador_mexe(client, cadastro, make_user, auth_as):
    auth_as(await make_user(permissions={"lojas_info": {"view": True, "edit": True}}))
    assert (await client.get(ROTA)).status_code == 200
    assert (await client.post(ROTA, json={"nome": "Nova"})).status_code == 403
    assert (await client.patch(f"{ROTA}/ml", json={"nome": "Z"})).status_code == 403
    assert (await client.post(f"{ROTA}/ml/mover", json={"direcao": "descer"})).status_code == 403
    assert (await client.get(f"{ROTA}/ml/uso")).status_code == 403
    assert (await client.delete(f"{ROTA}/site")).status_code == 403
    assert (await client.post(f"{ROTA}/excluir-varios", json={"ids": ["site"]})).status_code == 403
    assert _lista(await client.get(ROTA)) == [(c, n, i) for i, (c, n) in enumerate(ONZE, 1)]


async def test_nome_e_ordem_da_plataforma(db, cadastro):
    # Sem leitura: a reserva.
    assert svc.nome_da_plataforma("ml") == "ML"
    assert svc.nome_da_plataforma("Mercado Livre") == "ML"
    assert svc.nome_da_plataforma(Marketplace.ALIEXPRESS) == "AliExpress"
    assert svc.nome_da_plataforma("xyz") == "xyz"
    assert svc.nome_da_plataforma("xyz", padrao="Texto de hoje") == "Texto de hoje"
    assert svc.nome_da_plataforma(None) == ""
    assert svc.ordem_da_plataforma("site") == 11
    assert svc.ordem_da_plataforma("xyz") == 9999
    # Depois da leitura, o cadastro.
    await db.execute(text("UPDATE plataformas SET nome = 'Mercado Livre' WHERE codigo = 'ml'"))
    await db.commit()
    lista = await svc.plataformas_do_cadastro(db)
    assert [p["codigo"] for p in lista] == [c for c, _ in ONZE]
    assert svc.nome_da_plataforma("mercadolivre") == "Mercado Livre"
    assert svc.nome_da_plataforma("ml", lista) == "Mercado Livre"
    assert svc.nome_da_plataforma("ml", [{"codigo": "ml", "nome": "Outro", "ordem": 1}]) == "Outro"
    assert svc.codigos_das_plataformas()[:2] == ["ml", "shopee"]
    assert svc.codigo_da_plataforma(" Mercado Livre ") == "ml"
    assert svc.codigo_do_nome("Ação Êxito 2") == "acaoexito2"


async def test_leitura_que_falha_nao_estraga_a_transacao(db, cadastro, monkeypatch):
    await svc.plataformas_do_cadastro(db)  # guarda a leitura

    async def quebra(_session):
        await _session.execute(text("SELECT * FROM tabela_que_nao_existe"))

    monkeypatch.setattr(svc, "_ler", quebra)
    await db.execute(text("UPDATE plataformas SET nome = 'Shopee BR' WHERE codigo = 'shopee'"))
    lista = await svc.plataformas_do_cadastro(db)
    assert lista[1]["nome"] == "Shopee", "vale a última leitura"
    # A transação de quem chamou segue viva (o UPDATE de antes fica).
    assert (
        await db.execute(text("SELECT nome FROM plataformas WHERE codigo = 'shopee'"))
    ).scalar_one() == "Shopee BR"
    await db.rollback()
    monkeypatch.setattr(svc, "_ultima", None)
    assert [p["nome"] for p in await svc.plataformas_do_cadastro(db)][:1] == ["ML"]


# ================================================================ migration 0617

_MIGRATION = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "0617_plataformas.py"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0617", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _catalogo(db, schema: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f"{schema}.", "") if s else s

    p = {"s": schema, "t": "plataformas"}
    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, character_maximum_length, is_nullable, "
                "column_default FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = :t ORDER BY column_name"
            ),
            p,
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
            p,
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = :t ORDER BY indexname"
            ),
            p,
        )
    ).all()
    return {
        "colunas": [tuple(r[:4]) + (limpo(r[4]),) for r in colunas],
        "constraints": [(r[0], r[1], limpo(r[2])) for r in constraints],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


async def test_0617_igual_ao_model_semeia_as_onze_e_desce(db):
    mod = _carregar()
    assert mod.revision == "0617_plataformas"
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    raiz = Path(__file__).resolve().parent.parent
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    assert len(roteiro.get_heads()) == 1, roteiro.get_heads()

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0617"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # Só o que a 0617 toca: o enum de preços (como na produção, sem 'site') e a função do Histórico.
    await db.execute(
        text(
            f'CREATE TYPE "{rascunho}".pricing_platform AS ENUM ('
            "'mercadolivre','shopee','temu','amazon','aliexpress','tiktok','magalu','shein',"
            "'carrefour','netshoes')"
        )
    )
    await db.execute(
        text(
            f'CREATE FUNCTION "{rascunho}".historico_captura() RETURNS trigger LANGUAGE plpgsql '
            "AS $$ BEGIN RETURN NULL; END $$"
        )
    )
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
        assert da_migration == await _catalogo(db, modelo)
        linhas = (
            await db.execute(
                text(f'SELECT codigo, nome, ordem FROM "{rascunho}".plataformas ORDER BY ordem')
            )
        ).all()
        assert [tuple(r) for r in linhas] == [(c, n, i) for i, (c, n) in enumerate(ONZE, 1)]
        valores = (
            await db.execute(text(f'SELECT enum_range(NULL::"{rascunho}".pricing_platform)::text'))
        ).scalar_one()
        assert valores.endswith(",netshoes,site}")
        gatilho = (
            await db.execute(
                text(
                    "SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = :s AND c.relname = 'plataformas' "
                    "AND t.tgname = 'historico_captura'"
                ),
                {"s": rascunho},
            )
        ).scalar_one()
        assert gatilho == 1
        with pytest.raises(Exception, match="uq_plataformas_nome"):
            await db.execute(
                text(
                    f'INSERT INTO "{rascunho}".plataformas (codigo, nome, ordem) '
                    "VALUES ('x', 'SHOPEE', 99)"
                )
            )
        await db.rollback()

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert (await _catalogo(db, rascunho))["colunas"] == []
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
