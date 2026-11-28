"""Marcas M-150, M-151 e M-152 (Harry 28/11/2026) — o servidor.

- M-152: o campo novo `marcas.classes_inpi` (migration 0527): números inteiros de 1 a 45, sem
  repetir, até 6, em ordem numérica; o servidor recusa o resto SEM gravar; começa vazio; gravar as
  classes não mexe no texto antigo de `classe` (nem o contrário); a busca continua achando o que
  achava e passa a achar pelo número INTEIRO da classe ("18" acha a 18; "1" não acha a 18).
- M-151: os cinco valores do INPI continuam aceitos (nada muda no servidor); desmarcar grava
  nao_registrado.
- M-150: Empresa e Site saem da tela Marcas e são editados em E-mails pela MESMA gravação de
  Marcas (PATCH /api/marcas/{id}, permissão `marcas`), mandando só o campo mexido: funcao, tipo,
  obs (e classe) ficam como estavam. O grid de E-mails traz `company_id` e a razão social; a
  assinatura usa o site novo depois de gravar.
- A 0527 sobe igual ao modelo, com a coluna vazia nas marcas que já existem, desce e sobe de novo.
Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Base, Company, Marca, RedeSocial, UserRole

pytestmark = pytest.mark.asyncio


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _cria(client, nome: str, **extra: object) -> dict:
    r = await client.post("/api/marcas", json={"nome": nome, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _no_banco(db: AsyncSession, marca_id: str) -> Marca:
    return (
        await db.execute(
            select(Marca).where(Marca.id == marca_id).execution_options(populate_existing=True)
        )
    ).scalar_one()


# ================================================================ M-152: classes do INPI


async def test_marca_nova_nasce_sem_classes_e_grava_em_ordem(client, make_user, auth_as, db):
    await _admin(make_user, auth_as)
    m = await _cria(client, "7buyers", classe="vendas")
    assert m["classes_inpi"] == []
    # A célula grava a lista inteira a cada caixinha; volta em ordem numérica.
    r = await client.patch(f"/api/marcas/{m['id']}", json={"classes_inpi": [35]})
    assert r.status_code == 200, r.text
    assert r.json()["classes_inpi"] == [35]
    r = await client.patch(f"/api/marcas/{m['id']}", json={"classes_inpi": [35, 9, 18]})
    assert r.json()["classes_inpi"] == [9, 18, 35]
    # Seis é o máximo (as maiores cabem).
    r = await client.patch(
        f"/api/marcas/{m['id']}", json={"classes_inpi": [45, 44, 43, 42, 41, 40]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["classes_inpi"] == [40, 41, 42, 43, 44, 45]
    # O texto antigo continua guardado e não vira número.
    assert r.json()["classe"] == "vendas"
    no_banco = await _no_banco(db, m["id"])
    assert no_banco.classe == "vendas"
    assert no_banco.classes_inpi == [40, 41, 42, 43, 44, 45]
    # [] limpa; null não mexe (a coluna é NOT NULL).
    r = await client.patch(f"/api/marcas/{m['id']}", json={"classes_inpi": None, "obs": "x"})
    assert r.status_code == 200, r.text
    assert r.json()["classes_inpi"] == [40, 41, 42, 43, 44, 45]
    r = await client.patch(f"/api/marcas/{m['id']}", json={"classes_inpi": []})
    assert r.json()["classes_inpi"] == []
    assert (await _no_banco(db, m["id"])).classe == "vendas"


@pytest.mark.parametrize(
    ("classes", "code"),
    [
        ([0], "classes_inpi_fora"),
        ([46], "classes_inpi_fora"),
        ([-1, 3], "classes_inpi_fora"),
        ([18, 18], "classes_inpi_repetida"),
        ([1, 2, 3, 4, 5, 6, 7], "classes_inpi_limite"),
        (["18"], "classes_inpi_invalidas"),
        ([True], "classes_inpi_invalidas"),
        ([1.5], "classes_inpi_invalidas"),
        ("9, 18", "classes_inpi_invalidas"),
        (18, "classes_inpi_invalidas"),
    ],
)
async def test_servidor_recusa_classes_fora_da_regra_sem_gravar(
    client, make_user, auth_as, db, classes, code
):
    await _admin(make_user, auth_as)
    m = await _cria(client, "uranyx")
    ok = await client.patch(f"/api/marcas/{m['id']}", json={"classes_inpi": [9]})
    assert ok.status_code == 200
    r = await client.patch(f"/api/marcas/{m['id']}", json={"classes_inpi": classes, "obs": "y"})
    assert r.status_code == 422, r.text
    assert code in r.text
    # Nada foi gravado (nem o outro campo do mesmo pedido).
    no_banco = await _no_banco(db, m["id"])
    assert no_banco.classes_inpi == [9]
    assert no_banco.obs is None


async def test_classes_com_permissao_de_editar_marcas(client, make_user, auth_as, db):
    await _admin(make_user, auth_as)
    m = await _cria(client, "locagil")
    so_ve = await make_user(permissions={"marcas": {"view": True}})
    auth_as(so_ve)
    r = await client.patch(f"/api/marcas/{m['id']}", json={"classes_inpi": [39]})
    assert r.status_code == 403
    assert (await _no_banco(db, m["id"])).classes_inpi == []
    edita = await make_user(permissions={"marcas": {"view": True, "edit": True}})
    auth_as(edita)
    r = await client.patch(f"/api/marcas/{m['id']}", json={"classes_inpi": [39]})
    assert r.status_code == 200
    assert r.json()["classes_inpi"] == [39]


async def test_busca_pelo_numero_inteiro_da_classe_e_pelo_que_achava(client, make_user, auth_as):
    await _admin(make_user, auth_as)
    a = await _cria(client, "7buyers", classe="vendas")
    b = await _cria(client, "charlots", classe="malas", dominio="charlots.com")
    c = await _cria(client, "uranyx", classe="eletronicos")
    await client.patch(f"/api/marcas/{a['id']}", json={"classes_inpi": [9, 18, 35]})
    await client.patch(f"/api/marcas/{b['id']}", json={"classes_inpi": [18]})
    await client.patch(f"/api/marcas/{c['id']}", json={"classes_inpi": [1]})

    async def busca(termo: str) -> list[str]:
        r = await client.get("/api/marcas", params={"search": termo})
        assert r.status_code == 200, r.text
        return [m["nome"] for m in r.json()]

    assert await busca("18") == ["7buyers", "charlots"]
    # "1" acha só quem tem a classe 1 (não a 18).
    assert await busca("1") == ["uranyx"]
    assert await busca(" 35 ") == ["7buyers"]
    assert await busca("45") == []
    # Continua achando pelo que achava: o texto antigo da Classe, o domínio, o nome.
    assert await busca("malas") == ["charlots"]
    assert await busca("charlots.com") == ["charlots"]
    assert await busca("vend") == ["7buyers"]
    # Número grande não quebra a busca (a coluna é smallint).
    assert await busca("99999999999") == []


# ================================================================ M-151: INPI


async def test_inpi_cinco_valores_e_desmarcar_grava_nao_registrado(client, make_user, auth_as):
    await _admin(make_user, auth_as)
    m = await _cria(client, "7buyers")
    assert m["inpi_status"] == "nao_registrado"
    for valor in ("aguardando", "registrado", "nao_registrado", "indeferido", "expirado"):
        r = await client.patch(f"/api/marcas/{m['id']}", json={"inpi_status": valor})
        assert r.status_code == 200, r.text
        assert r.json()["inpi_status"] == valor
    r = await client.patch(f"/api/marcas/{m['id']}", json={"inpi_status": "outro"})
    assert r.status_code == 422


# ================================================================ M-150: Empresa e Site


async def test_gravar_um_campo_nao_apaga_empresa_site_funcao_tipo_obs(
    client, make_user, auth_as, db
):
    await _admin(make_user, auth_as)
    empresa = Company(apelido="7BUYERS", razao_social="7BUYERS CLUB SC")
    outra = Company(apelido="URANYX", razao_social="URANYX LLC")
    db.add_all([empresa, outra])
    await db.commit()
    m = await _cria(
        client,
        "7buyers",
        company_id=str(empresa.id),
        site="https://7buyers.com.br",
        funcao="vendas",
        tipo="cel",
        obs="nota",
        classe="vendas",
    )
    # Só o campo mexido (como a tela manda): os outros ficam.
    r = await client.patch(f"/api/marcas/{m['id']}", json={"dominio": "7buyers.com"})
    assert r.status_code == 200, r.text
    r = await client.patch(f"/api/marcas/{m['id']}", json={"company_id": str(outra.id)})
    assert r.json()["empresa_razao_social"] == "URANYX LLC"
    r = await client.patch(f"/api/marcas/{m['id']}", json={"site": "https://www.7buyers.com.br"})
    assert r.json()["site"] == "https://www.7buyers.com.br"
    r = await client.patch(f"/api/marcas/{m['id']}", json={"classes_inpi": [35]})
    assert r.status_code == 200
    no_banco = await _no_banco(db, m["id"])
    assert (no_banco.funcao, no_banco.tipo, no_banco.obs, no_banco.classe) == (
        "vendas",
        "cel",
        "nota",
        "vendas",
    )
    assert no_banco.company_id == outra.id
    assert no_banco.site == "https://www.7buyers.com.br"
    # Desmarcar a empresa grava vazio.
    r = await client.patch(f"/api/marcas/{m['id']}", json={"company_id": None})
    assert r.json()["company_id"] is None
    assert r.json()["empresa_razao_social"] is None
    assert (await _no_banco(db, m["id"])).site == "https://www.7buyers.com.br"


async def test_grid_de_emails_traz_a_empresa_e_a_assinatura_usa_o_site_novo(
    client, make_user, auth_as, db
):
    empresa = Company(apelido="URANYX", razao_social="URANYX LLC")
    db.add(empresa)
    await db.flush()
    uranyx = Marca(nome="charlots", slug="charlots-teste", site="https://charlots.com.br")
    sem = Marca(nome="7buyers", slug="7buyers-teste", company_id=empresa.id)
    db.add_all([uranyx, sem])
    await db.flush()
    db.add_all(
        [
            RedeSocial(marca_id=uranyx.id, plataforma="instagram", conta="charlots_x"),
            RedeSocial(marca_id=sem.id, plataforma="instagram", conta="buyers_x"),
        ]
    )
    await db.commit()
    auth_as(
        await make_user(
            permissions={
                "email_padroes": {"view": True, "edit": True},
                "marcas": {"view": True, "edit": True},
            }
        )
    )
    r = await client.get("/api/marca-emails")
    assert r.status_code == 200, r.text
    por_nome = {row["marca"]["nome"]: row["marca"] for row in r.json()["rows"]}
    assert por_nome["7buyers"]["company_id"] == str(empresa.id)
    assert por_nome["7buyers"]["empresa_razao_social"] == "URANYX LLC"
    assert por_nome["charlots"]["company_id"] is None
    assert por_nome["charlots"]["empresa_razao_social"] is None

    # A tela grava o Site pela rota de Marcas; a assinatura usa o valor novo.
    r = await client.patch(f"/api/marcas/{uranyx.id}", json={"site": "https://novo-site.com.br"})
    assert r.status_code == 200, r.text
    r = await client.get(f"/api/marca-emails/{uranyx.id}/assinatura", params={"tipo": "sac"})
    assert r.status_code == 200
    assert "novo-site.com.br" in r.json()["texto"]
    # O PUT dos e-mails devolve a linha com a empresa também.
    r = await client.put(f"/api/marca-emails/{sem.id}", json={"sac": "sac@7buyers.com.br"})
    assert r.status_code == 200, r.text
    assert r.json()["marca"]["empresa_razao_social"] == "URANYX LLC"


async def test_quem_so_ve_emails_nao_grava_empresa_nem_site(client, make_user, auth_as, db):
    m = Marca(nome="locagil", slug="locagil-teste", site="https://locagil.com.br")
    db.add(m)
    await db.commit()
    auth_as(await make_user(permissions={"email_padroes": {"view": True, "edit": True}}))
    r = await client.patch(f"/api/marcas/{m.id}", json={"site": "https://outro.com.br"})
    assert r.status_code == 403
    assert (await _no_banco(db, str(m.id))).site == "https://locagil.com.br"


# ================================================================ migration 0527

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _carregar(arquivo: str, nome: str):
    spec = importlib.util.spec_from_file_location(nome, _VERSOES / arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _coluna(db: AsyncSession, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT column_name, udt_name, is_nullable, column_default"
                    " FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'marcas' AND column_name = 'classes_inpi'"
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


async def test_migration_0527_sobe_igual_ao_modelo_vazia_e_desce(db: AsyncSession):
    mod = _carregar("0527_marcas_classes_inpi.py", "migration_0527")
    assert (mod.revision, mod.down_revision) == (
        "0527_marcas_classes_inpi",
        "0526_produto_categoria_venda",
    )
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0527"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(
        text(f'CREATE TABLE "{rascunho}".marcas (LIKE "{modelo}".marcas INCLUDING ALL)')
    )
    await db.execute(text(f'ALTER TABLE "{rascunho}".marcas DROP COLUMN classes_inpi'))
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".marcas (id, nome, slug, classe, created_at, updated_at)'
            " VALUES (gen_random_uuid(), '7buyers', '7buyers', 'vendas', now(), now())"
        )
    )
    await db.commit()
    mod.SCHEMA = rascunho
    try:
        await _passo(db, mod, "upgrade")
        feito = await _coluna(db, rascunho)
        assert len(feito) == 1
        assert feito == await _coluna(db, modelo)
        # A marca que já existia: sem classe nenhuma; o texto antigo continua.
        assert (
            await db.execute(text(f'SELECT classes_inpi, classe FROM "{rascunho}".marcas'))
        ).all() == [([], "vendas")]
        await _passo(db, mod, "downgrade")
        assert await _coluna(db, rascunho) == []
        assert (await db.execute(text(f'SELECT classe FROM "{rascunho}".marcas'))).all() == [
            ("vendas",)
        ]
        await _passo(db, mod, "upgrade")
        assert await _coluna(db, rascunho) == feito
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
