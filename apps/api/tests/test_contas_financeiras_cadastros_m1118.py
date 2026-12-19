"""M-1118 (Financeiro, 19/12/2026): Banco e Categoria da conta financeira viram cadastros próprios.

1. a migration 0712 (num schema rascunho, com dados como os da produção: 66 contas do tipo banco
   com os textos BB, BMP, BTG, INTER, MP, SANTANDER, stone e STONE): cria as duas tabelas, a
   carga, liga cada conta (empresa, agência, conta, Nome e ligações das Contas e do Consórcio
   ficam), as travas, e o downgrade que recusa quando apagaria cadastro;
2. a carga da M-1067 simulada e gravada DEPOIS da migration (a linha "MP" virou "mercado pago");
3. as rotas dos dois cadastros (só administrador): A–Z, minúsculas, repetido, em uso, a lixeira
   com o "só conferir", o que muda e o que não muda com uso, e renomear o banco troca o texto das
   contas;
4. a conta financeira pelos ids e pelo texto de hoje, as recusas, a linha MP editável, o inativo;
5. o Histórico e a IA do Gerente (as rotas que gravam em BLOQUEADAS).
Só dados de mentira (empresas, bancos e contas inventados).
"""

# ruff: noqa: S608 — o schema rascunho da migration é o do teste (conftest), não do usuário.
from __future__ import annotations

import asyncio
import re
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import nomes
from app.historico import sql as historico_sql
from app.models import (
    Banco,
    Base,
    Company,
    FinanceiroConsorcio,
    HistoricoAlteracao,
    HistoricoEvento,
    StoreInfo,
    UserRole,
)
from app.models.banco import ContaFinanceiraBanco, ContaFinanceiraCategoria
from app.services import gerente_rotas
from app.services.contas_financeiras_carga import carga
from tests.cadastro_conta_financeira import categoria, ligacoes, no_cadastro
from tests.test_conferencia_shopee_migration import _VERSOES, _carregar
from tests.test_historico import _liberar, _logar

CONTAS = "/api/bancos"
CATS = "/api/financeiro/contas-financeiras/categorias"
BANCOS = "/api/financeiro/contas-financeiras/bancos"
FORA = "Escolha um banco do cadastro"


@pytest_asyncio.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


@pytest_asyncio.fixture
async def empresas(db):
    linhas = [
        Company(razao_social="A", apelido="Atlas", cnpj="12345678000195"),
        Company(razao_social="B", apelido="Barbosa", cnpj="98765432000198"),
    ]
    db.add_all(linhas)
    await db.commit()
    return {"atlas": str(linhas[0].id), "barbosa": str(linhas[1].id)}


async def _ok(resposta, status: int = 200) -> dict:
    assert resposta.status_code == status, resposta.text
    return resposta.json() if resposta.content else {}


async def _recusa(resposta, status: int, mensagem: str, codigo: str | None = None) -> None:
    detalhe = resposta.json()["detail"]
    if isinstance(detalhe, dict):
        assert (resposta.status_code, detalhe["mensagem"]) == (status, mensagem), resposta.text
        if codigo:
            assert detalhe["code"] == codigo
    else:
        assert (resposta.status_code, detalhe) == (status, mensagem), resposta.text


async def _ids(db) -> dict[str, str]:
    """{nome: id} das categorias e dos bancos do cadastro (a carga do conftest)."""
    saida = {}
    for modelo in (ContaFinanceiraCategoria, ContaFinanceiraBanco):
        for linha in (await db.scalars(select(modelo))).all():
            chave = f"cat:{linha.nome}" if modelo is ContaFinanceiraCategoria else linha.nome
            saida[chave] = str(linha.id)
    return saida


async def _conta(client, empresa, banco="stone", agencia="1", conta="2", **mais) -> dict:
    corpo = {"company_id": empresa, "banco": banco, "agencia": agencia, "conta": conta, **mais}
    return await _ok(await client.post(CONTAS, json=corpo), 201)


# ═════════════════════════════════════════════════════════ 1. a migration 0712

_M0712 = _VERSOES / "0712_financeiro_conta_categorias_bancos.py"
# (banco, agência, conta, empresa) como na produção: 66 linhas do tipo banco, só textos.
_PRODUCAO = (
    [("BB", "1", f"bb-{i}", "atlas") for i in range(4)]
    + [("BMP", "2", f"bmp-{i}", "atlas" if i % 2 else "barbosa") for i in range(25)]
    + [("BTG", "3", "btg-0", "atlas")]
    + [("INTER", "4", f"inter-{i}", "barbosa") for i in range(4)]
    + [("MP", "5", "mp-0", "barbosa")]
    + [("SANTANDER", "6", "san-0", "atlas")]
    + [("stone", "7", "stone-min", "atlas")]
    + [("STONE", "7", f"stone-{i}", "atlas" if i % 3 else "barbosa") for i in range(29)]
)


def test_0712_na_corrente_e_nao_apaga():
    mod = _carregar(_M0712)
    assert (mod.revision, mod.down_revision) == (
        "0712_financeiro_conta_categorias_bancos",
        "0711_financeiro_categoria_grupos_tipos",
    )
    fonte = _M0712.read_text(encoding="utf-8")
    codigo = fonte.split('"""', 2)[2]
    subida = codigo.split("def downgrade")[0]
    subida = "\n".join(linha.split("#")[0] for linha in subida.splitlines())
    assert not re.search(r"\bDELETE\s+FROM\b|\bDROP\b|op\.drop_|bulk_insert", subida)
    assert "SET LOCAL lock_timeout = '5s'" in subida
    assert subida.count("_gatilho(") == 3  # a função e as duas tabelas
    # A carga igual à do servidor (os testes põem a mesma).
    from app.services import contas_financeiras_cadastros as regras

    assert mod.CATEGORIAS_INICIAIS == regras.CATEGORIAS_INICIAIS
    assert mod.BANCOS_INICIAIS == regras.BANCOS_INICIAIS
    assert mod.BANCOS_INATIVOS == regras.BANCOS_INATIVOS
    assert len(_PRODUCAO) == 66
    # A carga da M-1067 não roda na migration.
    assert "contas_financeiras_carga" not in subida.replace(
        "services/contas_financeiras_carga.py", ""
    )


class _Rascunho:
    """Um schema rascunho com `bancos` como a produção de hoje (0562 + 0698) e as tabelas que
    apontam para ela (cópias das do teste, sem as FKs de fora)."""

    def __init__(self, db: AsyncSession, nome: str) -> None:
        self.db, self.r, self.modelo = db, nome, Base.metadata.schema
        self.m562 = _carregar(_VERSOES / "0562_bancos.py")
        self.m698 = _carregar(_VERSOES / "0698_contas_financeiras.py")
        self.m712 = _carregar(_M0712)
        self.m562.SCHEMA = self.m698.SCHEMA = self.m712.SCHEMA = nome

    async def sql(self, comando: str, **params):
        res = await self.db.execute(text(comando), params)
        await self.db.commit()
        return res

    async def rodar(self, mod, passo: str) -> None:
        def _f(conn) -> None:
            ctx = MigrationContext.configure(conn, opts={"target_metadata": Base.metadata})
            with Operations.context(ctx):
                getattr(mod, passo)()

        await (await self.db.connection()).run_sync(_f)
        await self.db.commit()

    async def criar(self) -> None:
        r, modelo = self.r, self.modelo
        await self.sql(f'DROP SCHEMA IF EXISTS "{r}" CASCADE')
        await self.sql(f'CREATE SCHEMA "{r}"')
        for comando in historico_sql.funcoes(r):
            await self.sql(comando)
        for t in ("companies", "store_info", "financeiro_consorcio"):
            await self.sql(f'CREATE TABLE "{r}".{t} (LIKE "{modelo}".{t} INCLUDING ALL)')
        for t in ("store_info", "financeiro_consorcio"):
            await self.sql(f'ALTER TABLE "{r}".{t} DROP COLUMN banco_id')
        await self.rodar(self.m562, "upgrade")
        await self.rodar(self.m698, "upgrade")

    async def apagar(self) -> None:
        await self.db.rollback()
        await self.db.execute(text(f'DROP SCHEMA IF EXISTS "{self.r}" CASCADE'))
        await self.db.commit()

    async def colunas(self, tabela: str) -> list[str]:
        res = await self.sql(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_schema = :s AND table_name = :t ORDER BY ordinal_position",
            s=self.r,
            t=tabela,
        )
        return list(res.scalars().all())


async def _producao(rasc: _Rascunho, dono_id) -> dict:
    """As empresas, as 66 contas e algumas ligações (Contas e Consórcio), como na produção."""
    r = rasc.r
    empresas = {"atlas": uuid4(), "barbosa": uuid4()}
    for apelido, eid in empresas.items():
        await rasc.sql(
            f'INSERT INTO "{r}".companies (id, razao_social, apelido) VALUES (:i, :n, :a)',
            i=eid,
            n=apelido.upper(),
            a=apelido.capitalize(),
        )
    for banco, agencia, conta, empresa in _PRODUCAO:
        await rasc.sql(
            f'INSERT INTO "{r}".bancos (company_id, banco, agencia, conta, tipo, nome)'
            " VALUES (:e, :b, :ag, :ct, 'banco', :n)",
            e=empresas[empresa],
            b=banco,
            ag=agencia,
            ct=conta,
            n=f"{empresa} · {banco} · {conta}".lower(),
        )
    ids = dict((await rasc.sql(f'SELECT agencia || conta, id FROM "{r}".bancos')).all())
    # As ligações: contas de marketplace e uma cota do Consórcio.
    for plataforma, conta in (("ml", "7stone-1"), ("shopee", "2bmp-1"), ("tiktok", "1bb-0")):
        await rasc.sql(
            f'INSERT INTO "{r}".store_info (id, user_id, platform, account_name, banco_id)'
            " VALUES (:i, :u, :p, :a, :b)",
            i=uuid4(),
            u=dono_id,
            p=plataforma,
            a=f"loja {plataforma}",
            b=ids[conta],
        )
    await rasc.sql(
        f'INSERT INTO "{r}".financeiro_consorcio (id, emp, banco_id) VALUES (:i, :e, :b)',
        i=uuid4(),
        e="cota de teste",
        b=ids["4inter-0"],
    )
    return {"empresas": empresas, "ids": ids}


_FOTO = (
    "SELECT b.id, b.company_id, b.agencia, b.conta, b.nome, b.tipo, b.ativa,"
    ' (SELECT array_agg(s.id ORDER BY s.id) FROM "{r}".store_info s WHERE s.banco_id = b.id),'
    ' (SELECT array_agg(f.id ORDER BY f.id) FROM "{r}".financeiro_consorcio f'
    "  WHERE f.banco_id = b.id)"
    ' FROM "{r}".bancos b ORDER BY b.id'
)


async def test_0712_sobe_com_os_dados_da_producao_liga_e_desce(db, make_user):
    dono = await make_user()
    rasc = _Rascunho(db, f"{Base.metadata.schema}_m0712")
    r = rasc.r
    try:
        await rasc.criar()
        base = await _producao(rasc, dono.id)
        # Mais o que a produção não tem hoje, mas a 0698 deixa: carteira pela plataforma e sem
        # ela (pelo banco), caixa com texto de banco e um banco fora da lista.
        a = base["empresas"]["atlas"]
        for tipo, banco, plataforma, nome in (
            ("carteira", None, "Shopee", "shopee · solta"),
            ("carteira", "Mercado Pago", None, "mp · solta"),
            ("caixa", "Caixa Forte", None, "cofre"),
            ("banco", " Banco Novo X ", None, "atlas · novo"),
        ):
            await rasc.sql(
                f'INSERT INTO "{r}".bancos (company_id, banco, agencia, conta, tipo, nome,'
                " plataforma) VALUES (:e, :b, :ag, :ct, :t, :n, :p)",
                e=a,
                b=banco,
                ag="9" if tipo == "banco" else None,
                ct="9" if tipo == "banco" else None,
                t=tipo,
                n=nome,
                p=plataforma,
            )
        antes = (await rasc.sql(_FOTO.format(r=r))).all()
        assert len(antes) == 70

        await rasc.rodar(rasc.m712, "upgrade")

        # As linhas não mudaram (empresa, agência, conta, Nome, tipo, ativa e as ligações).
        assert (await rasc.sql(_FOTO.format(r=r))).all() == antes
        cats = dict(
            (
                await rasc.sql(f'SELECT nome, funciona_como FROM "{r}".conta_financeira_categorias')
            ).all()
        )
        assert cats == {"banco": "banco", "caixa": "caixa", "carteira": "carteira"}
        cadastro = {
            n: (c, at)
            for n, c, at in (
                await rasc.sql(
                    f'SELECT b.nome, c.nome, b.ativo FROM "{r}".conta_financeira_bancos b'
                    f' JOIN "{r}".conta_financeira_categorias c ON c.id = b.categoria_id'
                )
            ).all()
        }
        assert cadastro == {
            **dict.fromkeys(("bb", "btg", "inter", "santander", "stone"), ("banco", True)),
            "bmp": ("banco", False),
            **dict.fromkeys(
                ("amazon", "mercado pago", "shopee", "temu", "tiktok"), ("carteira", True)
            ),
            "banco novo x": ("banco", True),  # o texto fora da lista também vira cadastro
        }
        # Cada conta: a categoria do tipo e o banco de mesmo nome; o texto passa a ser o dele.
        ligadas = (
            await rasc.sql(
                "SELECT b.nome, b.tipo, c.nome, cb.nome, b.banco, b.plataforma"
                f' FROM "{r}".bancos b JOIN "{r}".conta_financeira_categorias c'
                " ON c.id = b.categoria_id"
                f' LEFT JOIN "{r}".conta_financeira_bancos cb ON cb.id = b.banco_cadastro_id'
            )
        ).all()
        por_nome = {x[0]: tuple(x[1:]) for x in ligadas}
        assert por_nome["shopee · solta"] == ("carteira", "carteira", "shopee", "shopee", "shopee")
        assert por_nome["mp · solta"] == (
            "carteira",
            "carteira",
            "mercado pago",
            "mercado pago",
            "mercado pago",
        )
        # O caixa fica sem banco; o texto dele fica como estava (e não vira cadastro).
        assert por_nome["cofre"] == ("caixa", "caixa", None, "Caixa Forte", None)
        assert por_nome["atlas · novo"] == ("banco", "banco", "banco novo x", "banco novo x", None)
        # A linha MP: "mercado pago" (da carteira), ainda no tipo banco, até a carga da M-1067.
        assert por_nome["barbosa · mp · mp-0"] == (
            "banco",
            "banco",
            "mercado pago",
            "mercado pago",
            None,
        )
        do_tipo_banco = [x for x in ligadas if x[1] == "banco"]
        assert len(do_tipo_banco) == 67 and all(x[3] == x[4] for x in do_tipo_banco)
        contagem = {}
        for x in do_tipo_banco:
            contagem[x[3]] = contagem.get(x[3], 0) + 1
        assert contagem == {
            "bb": 4,
            "bmp": 25,
            "btg": 1,
            "inter": 4,
            "mercado pago": 1,
            "santander": 1,
            "stone": 30,  # "stone" e "STONE" juntos
            "banco novo x": 1,
        }

        # As travas: o tipo banco pede o banco do cadastro; o caixa não tem; RESTRICT.
        for comando, trava in (
            (
                f"UPDATE \"{r}\".bancos SET banco_cadastro_id = NULL WHERE tipo = 'banco'",
                "ck_bancos_banco_do_cadastro",
            ),
            (
                f'UPDATE "{r}".bancos SET banco_cadastro_id = (SELECT id FROM'
                f" \"{r}\".conta_financeira_bancos WHERE nome = 'stone') WHERE tipo = 'caixa'",
                "ck_bancos_caixa_sem_banco",
            ),
            (f'UPDATE "{r}".bancos SET categoria_id = NULL', "categoria_id"),
            (
                f"DELETE FROM \"{r}\".conta_financeira_bancos WHERE nome = 'stone'",
                "fk_bancos_banco_cadastro_id_conta_financeira_bancos",
            ),
            (
                f"DELETE FROM \"{r}\".conta_financeira_categorias WHERE nome = 'carteira'",
                "fk_",
            ),
            (
                f"INSERT INTO \"{r}\".conta_financeira_bancos (nome, categoria_id) SELECT 'STONE',"
                f" id FROM \"{r}\".conta_financeira_categorias WHERE nome = 'banco'",
                "uq_conta_financeira_bancos_nome",
            ),
        ):
            with pytest.raises(Exception, match=trava):  # noqa: B017, PT011
                await rasc.sql(comando)
            await db.rollback()
        gatilhos = (
            (
                await rasc.sql(
                    "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid"
                    " JOIN pg_namespace n ON n.oid = c.relnamespace"
                    " WHERE n.nspname = :s AND t.tgname = 'historico_captura' ORDER BY 1",
                    s=r,
                )
            )
            .scalars()
            .all()
        )
        assert gatilhos == ["conta_financeira_bancos", "conta_financeira_categorias"]

        # Com cadastro a mais, o downgrade recusa e nada muda.
        await rasc.sql(
            f'INSERT INTO "{r}".conta_financeira_categorias (nome, funciona_como)'
            " VALUES ('poupança', 'banco')"
        )
        with pytest.raises(RuntimeError, match="0712 não desce"):
            await rasc.rodar(rasc.m712, "downgrade")
        await db.rollback()
        assert "categoria_id" in await rasc.colunas("bancos")
        await rasc.sql(f"DELETE FROM \"{r}\".conta_financeira_categorias WHERE nome = 'poupança'")
        await rasc.rodar(rasc.m712, "downgrade")
        assert "categoria_id" not in await rasc.colunas("bancos")
        assert "banco_cadastro_id" not in await rasc.colunas("bancos")
        existe = await rasc.sql(
            "SELECT to_regclass(:a), to_regclass(:b)",
            a=f'"{r}".conta_financeira_categorias',
            b=f'"{r}".conta_financeira_bancos',
        )
        assert tuple(existe.one()) == (None, None)
        # As linhas ficam; o texto fica o do cadastro.
        assert (await rasc.sql(_FOTO.format(r=r))).all() == antes
        textos = (await rasc.sql(f'SELECT DISTINCT banco FROM "{r}".bancos')).scalars().all()
        assert "STONE" not in textos and "stone" in textos and "MP" not in textos
        # E sobe de novo igual.
        await rasc.rodar(rasc.m712, "upgrade")
        assert (await rasc.sql(_FOTO.format(r=r))).all() == antes
    finally:
        await rasc.apagar()


async def test_0712_texto_comprido_nao_sobe_e_nada_muda(db):
    rasc = _Rascunho(db, f"{Base.metadata.schema}_m0712b")
    r = rasc.r
    try:
        await rasc.criar()
        await rasc.sql(
            f"INSERT INTO \"{r}\".companies (id, razao_social, apelido) VALUES (:i, 'E', 'e')",
            i=uuid4(),
        )
        await rasc.sql(
            f'INSERT INTO "{r}".bancos (company_id, banco, agencia, conta, tipo, nome)'
            f" SELECT id, :b, '1', '2', 'banco', 'e · x' FROM \"{r}\".companies",
            b="x" * 101,
        )
        with pytest.raises(RuntimeError, match="0712 não sobe"):
            await rasc.rodar(rasc.m712, "upgrade")
        await db.rollback()
        assert "categoria_id" not in await rasc.colunas("bancos")
        existe = await rasc.sql("SELECT to_regclass(:a)", a=f'"{r}".conta_financeira_categorias')
        assert existe.scalar_one() is None
    finally:
        await rasc.apagar()


# ═════════════════════════════════════ 2. a carga da M-1067 depois da migration


async def _copiar(rasc: _Rascunho, tabela: str) -> None:
    colunas = ", ".join(await rasc.colunas(tabela))
    await rasc.sql(
        f'INSERT INTO "{rasc.modelo}".{tabela} ({colunas})'
        f' SELECT {colunas} FROM "{rasc.r}".{tabela}'
    )


async def test_carga_m1067_simulada_e_gravada_depois_da_0712(client, db, make_user, auth_as):
    """A produção depois da 0712 (no schema do teste): a carga acha a linha MP pelo "mercado pago",
    faz dela carteira com a categoria e o banco do cadastro, cria as carteiras das contas de
    marketplace já com os dois e inativa as BMP. As listas das Contas e do Consórcio seguem."""
    dono = await make_user(role=UserRole.ADMIN)
    rasc = _Rascunho(db, f"{Base.metadata.schema}_m0712c")
    try:
        await rasc.criar()
        base = await _producao(rasc, dono.id)
        await rasc.rodar(rasc.m712, "upgrade")
        # O schema do teste fica igual à produção depois da 0712.
        await db.execute(delete(Banco))
        await db.execute(delete(ContaFinanceiraBanco))
        await db.execute(delete(ContaFinanceiraCategoria))
        await db.commit()
        for tabela in (
            "conta_financeira_categorias",
            "conta_financeira_bancos",
            "companies",
            "bancos",
            "store_info",
            "financeiro_consorcio",
        ):
            await _copiar(rasc, tabela)
    finally:
        await rasc.apagar()

    auth_as(dono)
    consorcio_antes = (await client.get(f"{CONTAS}/opcoes", params={"para": "consorcio"})).json()
    assert len(consorcio_antes) == 66  # todas do tipo banco (a MP também, até a carga)
    loja_ml = str(await db.scalar(select(StoreInfo.id).where(StoreInfo.platform == "ml")))
    opcoes_ml = (await client.get(f"{CONTAS}/opcoes", params={"conta": loja_ml})).json()

    r = await carga(db)
    assert not r.gravado
    assert len(r.inativar) == 25
    assert r.mp == '"barbosa · mp · mp-0" vira carteira Mercado Pago, nome "barbosa · mercado pago"'
    assert sorted((c["plataforma"], c["empresa"]) for c in r.carteiras) == [
        ("mercado pago", "Atlas"),
        ("shopee", "Atlas"),
        ("tiktok", "Atlas"),
    ]
    assert r.bancos_novos == [] and r.avisos == []
    assert await db.scalar(select(Banco.id).where(Banco.tipo == "carteira")) is None

    r = await carga(db, gravar=True)
    assert r.gravado
    db.expire_all()
    await db.refresh(dono)  # o login do teste é este objeto
    carteira_ = await categoria(db, "carteira")
    mp_cadastro = await db.scalar(
        select(ContaFinanceiraBanco).where(ContaFinanceiraBanco.nome == "mercado pago")
    )
    mp = await db.scalar(select(Banco).where(Banco.nome == "barbosa · mercado pago"))
    assert (mp.tipo, mp.categoria_id, mp.banco_cadastro_id, mp.banco, mp.plataforma) == (
        "carteira",
        carteira_.id,
        mp_cadastro.id,
        "mercado pago",
        "mercado pago",
    )
    assert (mp.agencia, mp.conta, mp.company_id) == (
        "5",
        "mp-0",
        base["empresas"]["barbosa"],
    )
    novas = (await db.scalars(select(Banco).where(Banco.store_info_id.is_not(None)))).all()
    assert len(novas) == 3
    for c in novas:
        assert c.tipo == "carteira" and c.categoria_id == carteira_.id
        cb = await db.get(ContaFinanceiraBanco, c.banco_cadastro_id)
        assert (c.banco, c.plataforma) == (cb.nome, cb.nome)
    inativas = await db.scalar(
        select(Banco.id).where(Banco.banco == "bmp", Banco.ativa.is_(True)).limit(1)
    )
    assert inativas is None
    # As 65 que seguem do tipo banco continuam na lista do Consórcio e das Contas.
    consorcio = (await client.get(f"{CONTAS}/opcoes", params={"para": "consorcio"})).json()
    assert {x["id"] for x in consorcio} == {x["id"] for x in consorcio_antes} - {str(mp.id)}
    depois_ml = (await client.get(f"{CONTAS}/opcoes", params={"conta": loja_ml})).json()
    assert depois_ml == opcoes_ml
    # A tela de hoje (Cadastros › Financeiro › Conta financeira) segue lendo e editando a MP.
    r2 = await client.patch(f"{CONTAS}/{mp.id}", json={"nome": "mp barbosa"})
    assert (await _ok(r2))["plataforma"] == "mercado pago"
    # De novo: nada a fazer.
    r = await carga(db, gravar=True)
    assert (r.inativar, r.mp, r.carteiras, r.ja_tinham) == ([], None, [], 3)


# ═════════════════════════════════════════════════════════ 3. as rotas dos cadastros


async def test_categorias_crud_a_z_minusculas_e_recusas(client, db, admin):
    lista = await _ok(await client.get(CATS))
    assert [(c["nome"], c["funciona_como"], c["ativa"]) for c in lista] == [
        ("banco", "banco", True),
        ("caixa", "caixa", True),
        ("carteira", "carteira", True),
    ]
    nova = await _ok(
        await client.post(CATS, json={"nome": "  Poupança ", "funciona_como": "banco"}), 201
    )
    assert (nova["nome"], nova["funciona_como"], nova["ativa"]) == ("poupança", "banco", True)
    nomes_az = [c["nome"] for c in await _ok(await client.get(CATS))]
    assert nomes_az == ["banco", "caixa", "carteira", "poupança"]
    repetida = "Já existe uma categoria com este nome."
    await _recusa(
        await client.post(CATS, json={"nome": "POUPANÇA", "funciona_como": "caixa"}),
        409,
        repetida,
        "categoria_repetida",
    )
    for corpo in (
        {"nome": "x", "funciona_como": "poupança"},
        {"nome": " ", "funciona_como": "banco"},
        {"nome": "x" * 101, "funciona_como": "banco"},
        {"funciona_como": "banco"},
        {"nome": "x"},
        {"nome": "x", "funciona_como": "banco", "outro": 1},
    ):
        assert (await client.post(CATS, json=corpo)).status_code == 422, corpo
    rota = f"{CATS}/{nova['id']}"
    await _recusa(await client.patch(rota, json={"nome": "Caixa"}), 409, repetida)
    for corpo in ({"nome": None}, {"ativa": None}, {"funciona_como": None}):
        assert (await client.patch(rota, json=corpo)).status_code == 422, corpo
    editada = await _ok(await client.patch(rota, json={"nome": "Reserva", "ativa": False}))
    assert (editada["nome"], editada["ativa"]) == ("reserva", False)
    editada = await _ok(await client.patch(rota, json={"funciona_como": "carteira"}))
    assert editada["funciona_como"] == "carteira"  # sem uso, muda
    assert (await client.delete(rota)).status_code == 204
    for metodo in ("patch", "delete"):
        extra = {"json": {"ativa": True}} if metodo == "patch" else {}
        r = await getattr(client, metodo)(rota, **extra)
        await _recusa(r, 404, "Categoria não encontrada.")


async def test_bancos_crud_e_a_categoria_do_banco(client, db, admin):
    ids = await _ids(db)
    lista = await _ok(await client.get(BANCOS))
    assert [b["nome"] for b in lista] == [
        "amazon",
        "bb",
        "bmp",
        "btg",
        "inter",
        "mercado pago",
        "santander",
        "shopee",
        "stone",
        "temu",
        "tiktok",
    ]
    bmp = next(b for b in lista if b["nome"] == "bmp")
    assert (bmp["ativo"], bmp["categoria"], bmp["funciona_como"]) == (False, "banco", "banco")
    novo = await _ok(
        await client.post(BANCOS, json={"nome": " Nubank ", "categoria_id": ids["cat:banco"]}),
        201,
    )
    assert (novo["nome"], novo["categoria"], novo["funciona_como"], novo["ativo"]) == (
        "nubank",
        "banco",
        "banco",
        True,
    )
    await _recusa(
        await client.post(BANCOS, json={"nome": "NUBANK", "categoria_id": ids["cat:banco"]}),
        409,
        "Já existe um banco com este nome.",
        "banco_repetido",
    )
    await _recusa(
        await client.post(BANCOS, json={"nome": "cofre", "categoria_id": ids["cat:caixa"]}),
        422,
        "Escolha uma categoria que funcione como banco ou carteira.",
    )
    await _recusa(
        await client.post(BANCOS, json={"nome": "cofre", "categoria_id": str(uuid4())}),
        422,
        "Categoria não encontrada.",
    )
    inativa = await _ok(
        await client.post(
            CATS, json={"nome": "antiga", "funciona_como": "carteira", "ativa": False}
        ),
        201,
    )
    await _recusa(
        await client.post(BANCOS, json={"nome": "pix", "categoria_id": inativa["id"]}),
        422,
        "Essa categoria está inativa: escolha outra.",
    )
    for corpo in ({"nome": "x"}, {"categoria_id": ids["cat:banco"]}, {"nome": "x" * 101}):
        assert (await client.post(BANCOS, json=corpo)).status_code == 422, corpo
    # Sem uso, a categoria do banco muda (para outra de banco ou carteira).
    rota = f"{BANCOS}/{novo['id']}"
    mudou = await _ok(await client.patch(rota, json={"categoria_id": ids["cat:carteira"]}))
    assert (mudou["categoria"], mudou["funciona_como"]) == ("carteira", "carteira")
    assert (await client.delete(rota)).status_code == 204
    await _recusa(await client.delete(rota), 404, "Banco não encontrado.")


async def test_em_uso_nao_sai_e_o_que_nao_muda(client, db, admin, empresas):
    """Categoria com 5 bancos e 4 contas financeiras; banco com 4 contas financeiras."""
    corrente = await _ok(
        await client.post(CATS, json={"nome": "corrente", "funciona_como": "banco"}), 201
    )
    bancos = [
        await _ok(
            await client.post(BANCOS, json={"nome": f"banco {n}", "categoria_id": corrente["id"]}),
            201,
        )
        for n in range(5)
    ]
    contas = [
        await _conta(
            client,
            empresas["atlas" if n % 2 else "barbosa"],
            categoria_id=corrente["id"],
            banco_cadastro_id=bancos[0]["id"],
            banco=None,
            conta=f"c-{n}",
        )
        for n in range(4)
    ]
    assert {(c["categoria"], c["banco"], c["tipo"]) for c in contas} == {
        ("corrente", "banco 0", "banco")
    }
    rota_cat, rota_banco = f"{CATS}/{corrente['id']}", f"{BANCOS}/{bancos[0]['id']}"
    await _recusa(
        await client.delete(rota_cat),
        409,
        "Em uso em 5 bancos e 4 contas financeiras.",
        "categoria_em_uso",
    )
    await _recusa(
        await client.patch(rota_cat, json={"funciona_como": "carteira"}),
        409,
        "Em uso em 5 bancos e 4 contas financeiras; o que a conta pede não muda.",
    )
    await _recusa(
        await client.delete(rota_banco), 409, "Em uso em 4 contas financeiras.", "banco_em_uso"
    )
    await _recusa(
        await client.patch(rota_banco, json={"categoria_id": str((await categoria(db)).id)}),
        409,
        "Em uso em 4 contas financeiras; a categoria não muda.",
    )
    # Desativar pode (a conta que já tem segue editável; a nova não escolhe).
    assert (await _ok(await client.patch(rota_banco, json={"ativo": False})))["ativo"] is False
    assert (await _ok(await client.patch(rota_cat, json={"ativa": False})))["ativa"] is False
    r = await client.patch(f"{CONTAS}/{contas[0]['id']}", json={"nome": "segue editável"})
    assert (await _ok(r))["nome"] == "segue editável"
    r = await client.patch(f"{CONTAS}/{contas[0]['id']}", json={"banco": "BANCO 0"})
    assert (await _ok(r))["banco"] == "banco 0"  # o mesmo banco, mesmo inativo
    r = await client.post(
        CONTAS,
        json={
            "company_id": empresas["atlas"],
            "categoria_id": corrente["id"],
            "banco_cadastro_id": bancos[1]["id"],
            "agencia": "1",
            "conta": "nova",
        },
    )
    await _recusa(r, 400, "Essa categoria está inativa: escolha outra")
    r = await client.post(
        CONTAS,
        json={"company_id": empresas["atlas"], "banco": "banco 0", "agencia": "1", "conta": "x"},
    )
    await _recusa(r, 400, "Esse banco está inativo: escolha outro")

    # A lixeira: "só conferir" e depois a exclusão com os mesmos ids.
    livre = bancos[4]["id"]
    conf = await _ok(
        await client.post(
            f"{BANCOS}/excluir-varios", json={"ids": [bancos[0]["id"], livre], "so_conferir": True}
        )
    )
    assert conf["detalhes"] == {bancos[0]["id"]: "em uso em 4 contas financeiras", livre: "sem uso"}
    feito = await _ok(
        await client.post(f"{BANCOS}/excluir-varios", json={"ids": [bancos[0]["id"], livre]})
    )
    assert feito["excluidos"] == [livre]
    assert feito["recusados"] == [
        {"id": bancos[0]["id"], "nome": "banco 0", "motivo": "Em uso em 4 contas financeiras."}
    ]
    conf = await _ok(
        await client.post(
            f"{CATS}/excluir-varios", json={"ids": [corrente["id"]], "so_conferir": True}
        )
    )
    assert conf["detalhes"] == {corrente["id"]: "em uso em 4 bancos e 4 contas financeiras"}
    assert (
        await db.scalar(select(ContaFinanceiraBanco.id).where(ContaFinanceiraBanco.id == livre))
        is None
    )


async def test_renomear_o_banco_troca_o_texto_das_contas(client, db, admin, empresas):
    banco = await _conta(client, empresas["atlas"], "STONE", nome="minha stone")
    carteira = await _ok(
        await client.post(
            CONTAS, json={"tipo": "carteira", "nome": "loja shopee", "plataforma": "Shopee"}
        ),
        201,
    )
    ids = await _ids(db)
    r = await client.patch(f"{BANCOS}/{ids['stone']}", json={"nome": "Stone Pagamentos"})
    assert (await _ok(r))["nome"] == "stone pagamentos"
    r = await client.patch(f"{BANCOS}/{ids['shopee']}", json={"nome": "Shopee Pay"})
    assert (await _ok(r))["nome"] == "shopee pay"
    por_id = {c["id"]: c for c in await _ok(await client.get(CONTAS))}
    assert (por_id[banco["id"]]["banco"], por_id[banco["id"]]["nome"]) == (
        "stone pagamentos",
        "minha stone",  # o Nome da conta não muda
    )
    assert (por_id[carteira["id"]]["banco"], por_id[carteira["id"]]["plataforma"]) == (
        "shopee pay",
        "shopee pay",
    )
    # O texto de hoje vale pelo nome novo; o antigo, não.
    await _conta(client, empresas["barbosa"], "Stone Pagamentos")
    await _recusa(
        await client.post(
            CONTAS,
            json={
                "company_id": empresas["barbosa"],
                "banco": "stone",
                "agencia": "1",
                "conta": "3",
            },
        ),
        400,
        FORA,
    )


async def test_cadastros_so_administrador(client, db, admin, make_user, auth_as):
    ids = await _ids(db)
    tudo = {"view": True, "edit": True, "delete": True}
    telas = ("lojas_info", "financeiro_consorcio", "empresa", "financeiro_contas")
    auth_as(await make_user(permissions=dict.fromkeys(telas, tudo)))
    for metodo, rota, corpo in (
        ("GET", CATS, None),
        ("POST", CATS, {"nome": "x", "funciona_como": "banco"}),
        ("PATCH", f"{CATS}/{ids['cat:banco']}", {"nome": "y"}),
        ("DELETE", f"{CATS}/{ids['cat:banco']}", None),
        ("POST", f"{CATS}/excluir-varios", {"ids": [ids["cat:banco"]]}),
        ("GET", BANCOS, None),
        ("POST", BANCOS, {"nome": "x", "categoria_id": ids["cat:banco"]}),
        ("PATCH", f"{BANCOS}/{ids['bb']}", {"nome": "y"}),
        ("DELETE", f"{BANCOS}/{ids['bb']}", None),
        ("POST", f"{BANCOS}/excluir-varios", {"ids": [ids["bb"]], "so_conferir": True}),
    ):
        r = await client.request(metodo, rota, json=corpo)
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "admin_only"), (metodo, rota)
    assert await _ids(db) == ids


# ═════════════════════════════════════════════════════════ 4. a conta financeira


async def test_conta_pelos_ids_e_pelo_texto_de_hoje(client, db, admin, empresas):
    ids = await _ids(db)
    pelos_ids = await _conta(
        client,
        empresas["atlas"],
        banco=None,
        categoria_id=ids["cat:banco"],
        banco_cadastro_id=ids["inter"],
    )
    assert (
        pelos_ids["tipo"],
        pelos_ids["categoria_id"],
        pelos_ids["categoria"],
        pelos_ids["funciona_como"],
        pelos_ids["banco_cadastro_id"],
        pelos_ids["banco"],
        pelos_ids["nome"],
    ) == ("banco", ids["cat:banco"], "banco", "banco", ids["inter"], "inter", "atlas · inter")
    # O GET devolve o mesmo.
    assert next(c for c in await _ok(await client.get(CONTAS)) if c["id"] == pelos_ids["id"]) == (
        pelos_ids
    )
    # O texto de hoje vale se bater com o cadastro (sem diferenciar maiúscula); fora, recusa.
    pelo_texto = await _conta(client, empresas["barbosa"], " INTER ")
    assert (pelo_texto["banco"], pelo_texto["banco_cadastro_id"]) == ("inter", ids["inter"])
    for texto in ("Itaú", "inter s.a.", "mp"):
        r = await client.post(
            CONTAS,
            json={"company_id": empresas["atlas"], "banco": texto, "agencia": "1", "conta": "9"},
        )
        await _recusa(r, 400, FORA)
    # O id manda; o texto junto tem de ser o dele.
    rota = f"{CONTAS}/{pelo_texto['id']}"
    await _recusa(
        await client.patch(rota, json={"banco_cadastro_id": ids["bb"], "banco": "inter"}), 400, FORA
    )
    for ruim in ("nao-e-id", str(uuid4()), 7):
        await _recusa(await client.patch(rota, json={"banco_cadastro_id": ruim}), 400, FORA)
        await _recusa(
            await client.patch(rota, json={"categoria_id": ruim}),
            400,
            "Escolha uma categoria do cadastro",
        )
    await _recusa(
        await client.patch(rota, json={"categoria_id": ids["cat:caixa"], "tipo": "banco"}),
        400,
        "Essa categoria não é desse tipo",
    )
    # Banco de outra categoria, escolhido agora: recusado.
    await _recusa(
        await client.patch(rota, json={"banco_cadastro_id": ids["shopee"]}),
        400,
        "Esse banco não é da categoria desta conta financeira",
    )
    # O caixa não tem banco.
    await _recusa(
        await client.post(
            CONTAS,
            json={
                "tipo": "caixa",
                "nome": "cofre",
                "company_id": empresas["atlas"],
                "banco_cadastro_id": ids["bb"],
            },
        ),
        400,
        "O caixa não tem banco",
    )
    # A carteira: o banco é opcional (como a plataforma de hoje) e, escolhido, vem do cadastro.
    sem = await _ok(await client.post(CONTAS, json={"tipo": "carteira", "nome": "solta"}), 201)
    assert (sem["banco"], sem["plataforma"], sem["banco_cadastro_id"]) == (None, None, None)
    com = await _ok(
        await client.post(
            CONTAS,
            json={
                "categoria_id": ids["cat:carteira"],
                "nome": "tk",
                "banco_cadastro_id": ids["tiktok"],
            },
        ),
        201,
    )
    assert (com["tipo"], com["banco"], com["plataforma"]) == ("carteira", "tiktok", "tiktok")
    await _recusa(
        await client.post(CONTAS, json={"tipo": "carteira", "nome": "y", "plataforma": "Nubank"}),
        400,
        FORA,
    )


async def test_trocar_so_a_categoria_tira_o_banco_que_nao_serve(client, db, admin, empresas):
    ids = await _ids(db)
    conta = await _conta(client, empresas["atlas"], "stone", agencia="0001", conta="777")
    rota = f"{CONTAS}/{conta['id']}"
    r = await _ok(await client.patch(rota, json={"categoria_id": ids["cat:carteira"]}))
    assert (r["tipo"], r["banco"], r["banco_cadastro_id"], r["plataforma"]) == (
        "carteira",
        None,
        None,
        None,
    )
    assert (r["agencia"], r["conta"]) == ("0001", "777")  # ficam
    # Volta para banco sem escolher o banco: falta dado, recusa como hoje.
    await _recusa(
        await client.patch(rota, json={"tipo": "banco"}), 400, "Preencha banco, agência e conta"
    )
    r = await _ok(await client.patch(rota, json={"tipo": "banco", "banco": "Stone"}))
    assert (r["tipo"], r["categoria"], r["banco"]) == ("banco", "banco", "stone")
    # Outra categoria que também funciona como banco: o banco "stone" (da categoria banco) não é
    # dela, sai; mandado junto, é recusado.
    poupanca = await _ok(
        await client.post(CATS, json={"nome": "poupança", "funciona_como": "banco"}), 201
    )
    await _recusa(
        await client.patch(rota, json={"categoria_id": poupanca["id"], "banco": "stone"}),
        400,
        "Esse banco não é da categoria desta conta financeira",
    )
    await _recusa(
        await client.patch(rota, json={"categoria_id": poupanca["id"]}),
        400,
        "Preencha banco, agência e conta",
    )
    # Só o tipo, de uma carteira: a categoria de mesmo nome primeiro.
    carteira = await _ok(await client.post(CONTAS, json={"tipo": "carteira", "nome": "w"}), 201)
    r = await _ok(
        await client.patch(
            f"{CONTAS}/{carteira['id']}",
            json={"tipo": "banco", "company_id": empresas["atlas"], "banco": "bb"}
            | {"agencia": "1", "conta": "2"},
        )
    )
    assert (r["categoria"], r["banco"]) == ("banco", "bb")


async def test_linha_mp_segue_editavel(client, db, admin, empresas):
    """A linha MP depois da 0712: tipo banco, banco "mercado pago" (da categoria carteira)."""
    mp = Banco(
        company_id=empresas["barbosa"],
        banco="mercado pago",
        agencia="1",
        conta="9",
        nome="barbosa · mp",
        categoria_id=(await categoria(db, "banco")).id,
        banco_cadastro_id=(await ligacoes(db, "mercado pago", tipo="carteira"))[
            "banco_cadastro_id"
        ],
    )
    db.add(mp)
    await db.commit()
    rota = f"{CONTAS}/{mp.id}"
    for corpo in (
        {"nome": "barbosa · mp antigo"},
        {"agencia": "2"},
        {"ativa": False},
        {"banco": "Mercado Pago"},  # o mesmo banco
    ):
        await _ok(await client.patch(rota, json=corpo))
    r = await client.patch(rota, json={"banco": "shopee"})
    await _recusa(r, 400, "Esse banco não é da categoria desta conta financeira")
    r = await _ok(await client.patch(rota, json={"banco": "BTG"}))
    assert (r["banco"], r["tipo"]) == ("btg", "banco")


async def test_cadastro_novo_vale_na_conta(client, db, admin, empresas):
    """Banco e categoria criados pelas rotas novas entram na conta (pelos ids e pelo texto)."""
    ids = await _ids(db)
    novo = await _ok(
        await client.post(BANCOS, json={"nome": "Itaú", "categoria_id": ids["cat:banco"]}), 201
    )
    conta = await _conta(client, empresas["atlas"], "ITAÚ")
    assert (conta["banco"], conta["banco_cadastro_id"]) == ("itaú", novo["id"])
    await no_cadastro(db, "Ágora")  # o ajudante dos testes faz o mesmo
    assert (await _conta(client, empresas["atlas"], "ágora", conta="5"))["banco"] == "ágora"


# ═════════════════════════════════════════════════════════ 5. Histórico e IA do Gerente


def test_ia_do_gerente_le_e_nao_grava_nos_cadastros():
    for base, chave in ((CATS, "categoria_id"), (BANCOS, "banco_id")):
        for rota in (
            f"POST {base}",
            f"PATCH {base}/{{{chave}}}",
            f"DELETE {base}/{{{chave}}}",
            f"POST {base}/excluir-varios",
        ):
            assert gerente_rotas.BLOQUEADAS.get(rota) == "dinheiro", rota
            assert rota not in gerente_rotas.CUIDADOS
        assert f"GET {base}" not in gerente_rotas.BLOQUEADAS


def test_historico_frases_telas_e_campos():
    assert nomes.tela_da_api(CONTAS) == "Cadastros › Financeiro › Conta financeira"
    assert nomes.tela_da_api(f"{CATS}/excluir-varios") == (
        "Cadastros › Financeiro › Conta financeira › Categoria"
    )
    assert nomes.tela_da_api(f"{BANCOS}/1") == "Cadastros › Financeiro › Conta financeira › Banco"
    assert nomes.ACOES[("POST", CONTAS)] == "cadastrou uma conta financeira"
    assert nomes.ACOES[("PATCH", f"{CONTAS}/{{banco_id}}")] == "alterou uma conta financeira"
    assert nomes.ACOES[("DELETE", f"{CONTAS}/{{banco_id}}")] == "excluiu uma conta financeira"
    assert nomes.ACOES[("POST", f"{CONTAS}/excluir-varios")] == (
        "excluiu contas financeiras (várias de uma vez)"
    )
    assert nomes.FRASES[("POST", BANCOS)] == "cadastrou um banco de conta financeira"
    assert nomes.FRASES[("PATCH", f"{CATS}/{{categoria_id}}")] == (
        "alterou uma categoria de conta financeira"
    )
    assert nomes.nome_campo("funciona_como", "conta_financeira_categorias") == "O que a conta pede"
    assert nomes.nome_campo("categoria_id", "conta_financeira_bancos") == "Categoria"
    for tabela in ("conta_financeira_categorias", "conta_financeira_bancos"):
        assert tabela in nomes.TABELAS
        assert not historico_sql.EXCLUIDAS.search(tabela)
    assert historico_sql.EXCLUIDAS.search("bancos")  # a conta financeira segue fora


async def test_historico_dos_tres(client, db, make_user, empresas):
    eu = await make_user(role=UserRole.ADMIN)
    await _liberar(db, eu)
    _logar(client, eu)
    await db.execute(delete(HistoricoEvento))
    await db.commit()
    ids = await _ids(db)
    cat = await _ok(
        await client.post(CATS, json={"nome": "Poupança", "funciona_como": "banco"}), 201
    )
    banco = await _ok(
        await client.post(BANCOS, json={"nome": "Nubank", "categoria_id": cat["id"]}), 201
    )
    await _ok(await client.patch(f"{BANCOS}/{banco['id']}", json={"nome": "Nu"}))
    conta = await _conta(client, empresas["atlas"], "stone", agencia="AG-777", conta="CC-888")
    await _ok(
        await client.patch(
            f"{CONTAS}/{conta['id']}", json={"categoria_id": cat["id"], "banco": "nu"}
        )
    )
    await _ok(await client.patch(f"{CONTAS}/{conta['id']}", json={"tipo": "caixa"}))
    assert (await client.delete(f"{CONTAS}/{conta['id']}")).status_code == 204
    assert (await client.delete(f"{BANCOS}/{banco['id']}")).status_code == 204
    r = await client.post(f"{CATS}/excluir-varios", json={"ids": [cat["id"]], "so_conferir": True})
    await _ok(r)
    assert (await client.delete(f"{CATS}/{cat['id']}")).status_code == 204
    assert ids["cat:banco"]  # a carga segue

    tela = await client.get("/api/historico")
    assert not any(x in tela.text for x in ("AG-777", "CC-888")), "sem agência e conta"
    itens = [(i["acao"], i["itens"], i["tela"]) for i in tela.json()["items"]][::-1]
    t_cat = "Cadastros › Financeiro › Conta financeira › Categoria"
    t_banco = "Cadastros › Financeiro › Conta financeira › Banco"
    t_conta = "Cadastros › Financeiro › Conta financeira"
    assert [(a, t) for a, _i, t in itens] == [
        ("cadastrou uma categoria de conta financeira", t_cat),
        ("cadastrou um banco de conta financeira", t_banco),
        ("alterou um banco de conta financeira", t_banco),
        ("cadastrou uma conta financeira", t_conta),
        ("alterou uma conta financeira", t_conta),
        ("alterou uma conta financeira", t_conta),
        ("excluiu uma conta financeira", t_conta),
        ("excluiu um banco de conta financeira", t_banco),
        ("excluiu uma categoria de conta financeira", t_cat),
    ]
    assert itens[4][1] == "atlas · stone · categoria banco → poupança · banco stone → nu"
    assert itens[5][1] == "atlas · stone · categoria poupança → caixa · banco nu → —"
    gravadas = (
        await db.execute(
            select(HistoricoAlteracao.tabela, HistoricoAlteracao.operacao)
            .where(HistoricoAlteracao.tabela.like("conta_financeira_%"))
            .order_by(HistoricoAlteracao.id)
        )
    ).all()
    assert [tuple(g) for g in gravadas] == [
        ("conta_financeira_categorias", "I"),
        ("conta_financeira_bancos", "I"),
        ("conta_financeira_bancos", "U"),
        ("conta_financeira_bancos", "D"),
        ("conta_financeira_categorias", "D"),
    ]


async def test_consorcio_e_contas_seguem_com_a_conta_do_tipo_banco(client, db, admin, empresas):
    banco = await _conta(client, empresas["atlas"], "inter")
    r = await client.post("/api/financeiro/consorcio", json={"emp": "x", "banco_id": banco["id"]})
    assert r.status_code == 201, r.text
    loja = StoreInfo(user_id=admin.id, platform="ml", account_name="z", banco_id=banco["id"])
    db.add(loja)
    await db.commit()
    lista = {c["id"]: c for c in await _ok(await client.get(CONTAS))}
    assert lista[banco["id"]]["contas_marketplace"][0]["id"] == str(loja.id)
    # Em uso, o tipo não muda (nem pela categoria).
    await _recusa(
        await client.patch(
            f"{CONTAS}/{banco['id']}", json={"categoria_id": str((await categoria(db, "caixa")).id)}
        ),
        409,
        "Conta financeira em uso em 1 conta e 1 cota do Consórcio; a categoria não pode mudar",
    )
    assert (
        await db.get(FinanceiroConsorcio, (await db.scalar(select(FinanceiroConsorcio.id))))
    ).banco_id


async def test_dois_iguais_ao_mesmo_tempo(client, db, admin):
    """O índice único (sem diferenciar maiúscula) barra o segundo: 409, nunca 500."""
    ids = await _ids(db)
    for rota, corpo in (
        (CATS, {"nome": "Reserva", "funciona_como": "banco"}),
        (BANCOS, {"nome": "Nubank", "categoria_id": ids["cat:banco"]}),
    ):
        respostas = await asyncio.gather(*(client.post(rota, json=corpo) for _ in range(4)))
        assert sorted(r.status_code for r in respostas) == [201, 409, 409, 409], rota
