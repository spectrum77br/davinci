"""M-1123 (19/12/2026): o nome da conta (apelido) da Empresas gravado sempre em minúsculas.

Pedido do dono: "Pode colocar tudo em letra minúscula até no cadastro de empresas." O que se
garante aqui:

- o servidor grava o apelido com strip().lower() no criar e no editar (as mesmas rotas da IA do
  Gerente); editar só a obs não mexe no apelido; a razão social fica como foi digitada;
- a carga antiga da planilha (cutover/populate_xlsx.py) grava em minúsculas também;
- a migração 0714 troca os apelidos gravados com maiúscula ou espaço nas pontas (as 24 de 19/12),
  marca "Sistema" no Histórico, não troca a que ficaria repetida (e imprime o nome), pode rodar de
  novo sem mudar nada e não volta os nomes no downgrade;
- o que o CLIENTE lê não fica em minúsculas: a assinatura do e-mail da loja e o nome de quem
  responde na Magalu passam por lojas._com_inicial_maiuscula ("kia" → "Kia").
"""

# ruff: noqa: S608 — SQL montado só com o schema de teste deste arquivo
from __future__ import annotations

import importlib.util
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.cutover import populate_xlsx
from app.historico import sql as historico_sql
from app.models import (
    AtendimentoConversa,
    Base,
    Company,
    Integration,
    IntegrationPlatform,
    Store,
    UserRole,
)
from app.models.enums import Marketplace
from app.security.cipher import encrypt_json
from app.services.atendimento import magalu
from app.services.mail_atendimento import responder

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0714_empresas_apelido_minusculas.py"

# As 50 empresas de 19/12/2026 (só os apelidos, nomes de empresa): 24 com maiúscula ou espaço.
COM_MAIUSCULA = [
    "Aguiar", "Alto", "ATLAS", "ATV", "Barbosa", "Dream", "Forpaper", "Injox", "Inova", "Jlas",
    "Jlas2", "KFA", "KFA2", "Kia", "Lucas MEI", "Luminin", "Marquezini", "Minas", "Mini", "MOVA",
    "Nexus", "Victor MEI", "Vita", "VR ",
]  # fmt: skip
JA_MINUSCULAS = [
    "7buyers", "agil", "aguiar2", "cedro", "charqueada", "constantino", "counhago", "dream 2",
    "electracont", "eron", "eron2", "estancia", "fiore", "luno", "makisa", "mega", "oliveira",
    "poofy", "rafael", "reserva", "ribeira", "terra", "uranyx llc", "velasco", "vortan", "zorvex",
]  # fmt: skip


# ─────────────── servidor: criar e editar ───────────────


@pytest.mark.asyncio
async def test_criar_grava_o_apelido_em_minusculas_e_a_razao_como_veio(client, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.post(
        "/api/companies",
        json={"razao_social": "Dream Três Comércio LTDA", "apelido": " Dream 3 "},
    )
    assert r.status_code == 201, r.text
    assert r.json()["apelido"] == "dream 3"
    assert r.json()["razao_social"] == "Dream Três Comércio LTDA"


@pytest.mark.asyncio
async def test_editar_grava_minusculas_e_so_a_obs_nao_mexe_no_apelido(
    client, make_user, auth_as, db: AsyncSession
):
    auth_as(await make_user(role=UserRole.ADMIN))
    # Uma empresa gravada antes da M-1123 (com maiúscula), direto no banco.
    antiga = Company(razao_social="KIA COMERCIO LTDA", apelido="Kia")
    db.add(antiga)
    await db.commit()
    cid = antiga.id

    # Só a obs: o apelido fica como está gravado.
    r = await client.patch(f"/api/companies/{cid}", json={"obs": "só a obs"})
    assert r.status_code == 200, r.text
    assert (r.json()["apelido"], r.json()["obs"]) == ("Kia", "só a obs")

    r = await client.patch(f"/api/companies/{cid}", json={"apelido": "ATLAS"})
    assert r.status_code == 200, r.text
    assert r.json()["apelido"] == "atlas"
    assert r.json()["razao_social"] == "KIA COMERCIO LTDA", "a razão social gravada igual"
    db.expire_all()
    gravada = (await db.execute(select(Company).where(Company.id == cid))).scalar_one()
    assert (gravada.apelido, gravada.razao_social) == ("atlas", "KIA COMERCIO LTDA")


@pytest.mark.asyncio
async def test_carga_da_planilha_grava_o_apelido_em_minusculas():
    class ConexaoFalsa:
        def __init__(self) -> None:
            self.args: list[tuple] = []

        async def fetchrow(self, _sql, *args):
            self.args.append(args)
            return {"id": uuid4()}

    conn = ConexaoFalsa()
    usados: set[str] = set()
    e = {
        "razao_social": "KFA COMERCIO LTDA",
        "apelido_raw": " KFA ",
        "uf": "SP",
        "cnpj": None,
        "inscricao_estadual": None,
        "obs": None,
    }
    await populate_xlsx.upsert_company(conn, "davinci", e, usados)
    await populate_xlsx.upsert_company(conn, "davinci", {**e, "apelido_raw": "kfa"}, usados)
    assert [a[:2] for a in conn.args] == [
        ("KFA COMERCIO LTDA", "kfa"),
        ("KFA COMERCIO LTDA", "kfa-2"),  # a repetida ganha o sufixo, como antes
    ]


# ─────────────── migração 0714 ───────────────


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0714_m1123", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rodar(mod, passo: str):
    def _fazer(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    return _fazer


def _simular(mod):
    def _fazer(conn):
        return mod.simular(conn)

    return _fazer


async def _rascunho(db: AsyncSession, modelo: str, r: str) -> None:
    """O banco de antes da 0714: companies (cópia com o gatilho do Histórico) e as tabelas do
    Histórico."""
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    for comando in historico_sql.funcoes(r):
        await db.execute(text(comando))
    for tabela in ("historico_alteracao", "historico_evento"):
        await db.execute(
            text(f'CREATE TABLE "{r}".{tabela} (LIKE "{modelo}".{tabela} INCLUDING ALL)')
        )
    await db.execute(
        text(
            f'CREATE TABLE "{r}".companies (LIKE "{modelo}".companies '
            "INCLUDING DEFAULTS INCLUDING CONSTRAINTS)"
        )
    )
    await db.execute(text(historico_sql.criar_gatilho(r, "companies")))
    await db.commit()


async def _inserir(db: AsyncSession, r: str, apelido: str) -> UUID:
    id_ = uuid4()
    await db.execute(
        text(f'INSERT INTO "{r}".companies (id, razao_social, apelido) VALUES (:i, :rs, :a)'),
        {"i": id_, "rs": f"{apelido.strip().upper()} Comércio LTDA", "a": apelido},
    )
    return id_


async def _empresas(db: AsyncSession, r: str) -> dict[UUID, tuple[str, str]]:
    linhas = await db.execute(text(f'SELECT id, apelido, razao_social FROM "{r}".companies'))
    return {x[0]: (x[1], x[2]) for x in linhas.all()}


async def test_0714_troca_as_24_marca_sistema_roda_de_novo_e_nao_desce(db, capsys):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0714_empresas_apelido_minusculas",
        "0710_flex_varredura_tags",
    )
    modelo = Base.metadata.schema
    r = f"{modelo}_m0714"
    await _rascunho(db, modelo, r)
    mod.SCHEMA = r
    try:
        ids = {a: await _inserir(db, r, a) for a in COM_MAIUSCULA + JA_MINUSCULAS}
        await db.commit()
        antes = await _empresas(db, r)
        assert len(antes) == 50

        # A simulação (os mesmos SELECTs que rodam na produção, só leitura).
        assert await (await db.connection()).run_sync(_simular(mod)) == {
            "trocam": 24,
            "repetidas": [],
        }
        await db.commit()

        await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
        await db.commit()
        assert (
            "[0714] empresas com o nome da conta em minúsculas: 24; que ficaram como estavam por "
            "repetir o nome: 0" in capsys.readouterr().out
        )
        depois = await _empresas(db, r)
        assert {depois[ids[a]][0] for a in COM_MAIUSCULA} == {
            a.strip().lower() for a in COM_MAIUSCULA
        }
        assert depois[ids["VR "]][0] == "vr", "o espaço do fim sai"
        assert depois[ids["Lucas MEI"]][0] == "lucas mei"
        assert all(depois[ids[a]][0] == a for a in JA_MINUSCULAS), "as já minúsculas ficam"
        assert {i: v[1] for i, v in depois.items()} == {i: v[1] for i, v in antes.items()}, (
            "a razão social gravada igual"
        )

        # O Histórico: as 24 pelo gatilho e UM evento "Sistema" com elas.
        evento = (
            await db.execute(
                text(
                    "SELECT req_id, ator_id, ator_nome, via, tela, n_alteracoes "
                    f'FROM "{r}".historico_evento'
                )
            )
        ).one()
        assert evento[1:] == (None, "Sistema", "sistema", "Cadastros › Empresas", 24)
        mudadas = (
            await db.execute(
                text(f'SELECT tabela, operacao FROM "{r}".historico_alteracao WHERE req_id = :q'),
                {"q": evento[0]},
            )
        ).all()
        assert sorted(tuple(m) for m in mudadas) == [("companies", "U")] * 24
        assert (
            await db.execute(text("SELECT current_setting('davinci.ator', true)"))
        ).scalar_one() in (None, "")

        # De novo: nada muda, nenhum evento novo.
        await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
        await db.commit()
        assert "[0714] empresas com o nome da conta em minúsculas: 0;" in capsys.readouterr().out
        assert await _empresas(db, r) == depois
        assert await db.scalar(text(f'SELECT count(*) FROM "{r}".historico_evento')) == 1

        # O downgrade não volta os nomes (o antes fica no Histórico).
        await (await db.connection()).run_sync(_rodar(mod, "downgrade"))
        await db.commit()
        assert await _empresas(db, r) == depois
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


async def test_0714_nao_troca_a_que_ficaria_repetida_e_imprime_o_nome(db, capsys):
    mod = _carregar()
    modelo = Base.metadata.schema
    r = f"{modelo}_m0714b"
    await _rascunho(db, modelo, r)
    mod.SCHEMA = r
    try:
        mini = await _inserir(db, r, "Mini")
        ja = await _inserir(db, r, "mini")
        kfa = await _inserir(db, r, "KFA")
        kfa_espaco = await _inserir(db, r, "kfa ")
        dream = await _inserir(db, r, "Dream")
        dream2 = await _inserir(db, r, "dream 2")
        await db.commit()
        simulado = await (await db.connection()).run_sync(_simular(mod))
        assert simulado["trocam"] == 1
        assert sorted(simulado["repetidas"]) == sorted(["KFA", "Mini", "kfa "])
        await db.commit()
        await (await db.connection()).run_sync(_rodar(mod, "upgrade"))
        await db.commit()
        saida = capsys.readouterr().out
        assert "[0714] não troquei 'Mini': ficaria com o mesmo nome de outra empresa" in saida
        assert "[0714] não troquei 'KFA'" in saida
        assert "[0714] não troquei 'kfa '" in saida
        assert "minúsculas: 1; que ficaram como estavam por repetir o nome: 3" in saida
        apelidos = {i: v[0] for i, v in (await _empresas(db, r)).items()}
        assert apelidos == {
            mini: "Mini",
            ja: "mini",
            kfa: "KFA",
            kfa_espaco: "kfa ",
            dream: "dream",  # "dream" e "dream 2" são diferentes
            dream2: "dream 2",
        }
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


# ─────────────── o que o cliente lê ───────────────


async def _loja_da(
    db: AsyncSession,
    user,
    apelido: str,
    plataforma,
    marketplace,
    nome_integracao: str | None = None,
) -> Integration:
    integ = Integration(
        user_id=user.id,
        platform=plataforma,
        name=nome_integracao if nome_integracao is not None else apelido,
        credentials=encrypt_json({"access_token": "t"}),
    )
    db.add(integ)
    company = Company(razao_social=f"{apelido.upper()} COMERCIO LTDA", apelido=apelido)
    db.add(company)
    await db.flush()
    db.add(Store(company_id=company.id, marketplace=marketplace, integration_id=integ.id))
    await db.commit()
    await db.refresh(integ)
    return integ


@pytest.mark.asyncio
async def test_assinatura_do_email_da_loja_sai_com_a_inicial_maiuscula(db, make_user):
    user = await make_user(role=UserRole.ADMIN)
    integ = await _loja_da(db, user, "kia", IntegrationPlatform.AMAZON, Marketplace.AMAZON)
    conversa = AtendimentoConversa(
        plataforma="amazon", canal="email", integration_id=integ.id, conta="kia", dados={}
    )
    assert await responder.assinatura(db, conversa) == ("Atenciosamente,\nKia", "")


@pytest.mark.asyncio
async def test_quem_responde_na_magalu_sai_com_a_inicial_maiuscula(db, make_user):
    user = await make_user(role=UserRole.ADMIN)
    integ = await _loja_da(db, user, "lucas mei", IntegrationPlatform.MAGALU, Marketplace.MAGALU)
    assert await magalu._quem_assina(db, integ) == "Lucas Mei"


@pytest.mark.asyncio
async def test_nome_com_maiuscula_fica_como_esta(db, make_user):
    # O apelido override da loja ("Apelido override" em Cadastros › Contas) não muda.
    user = await make_user(role=UserRole.ADMIN)
    integ = await _loja_da(db, user, "mega", IntegrationPlatform.MAGALU, Marketplace.MAGALU)
    store = (await db.execute(select(Store).where(Store.integration_id == integ.id))).scalar_one()
    store.apelido_override = "Marquezini"
    await db.commit()
    assert await magalu._quem_assina(db, integ) == "Marquezini"


@pytest.mark.asyncio
async def test_sigla_da_integracao_fica_vr_no_email_e_na_magalu(db, make_user):
    # Revisão da junção 1122–1123: a integração "VR " com a empresa "vr" assinava "Vr".
    user = await make_user(role=UserRole.ADMIN)
    integ = await _loja_da(
        db, user, "vr", IntegrationPlatform.AMAZON, Marketplace.AMAZON, nome_integracao="VR "
    )
    conversa = AtendimentoConversa(
        plataforma="amazon", canal="email", integration_id=integ.id, conta="VR", dados={}
    )
    assert await responder.assinatura(db, conversa) == ("Atenciosamente,\nVR", "")
    integ_m = await _loja_da(
        db, user, "vr", IntegrationPlatform.MAGALU, Marketplace.MAGALU, nome_integracao="VR"
    )
    assert await magalu._quem_assina(db, integ_m) == "VR"


@pytest.mark.asyncio
async def test_integracao_minuscula_continua_com_inicial_maiuscula(db, make_user):
    user = await make_user(role=UserRole.ADMIN)
    integ = await _loja_da(
        db, user, "kia", IntegrationPlatform.MAGALU, Marketplace.MAGALU, nome_integracao="kia"
    )
    assert await magalu._quem_assina(db, integ) == "Kia"


def test_nome_para_o_cliente_puro():
    from app.services.atendimento import lojas

    class _I:
        def __init__(self, name):
            self.name = name

    assert lojas.nome_para_o_cliente("vr", _I("VR ")) == "VR"
    assert lojas.nome_para_o_cliente("vr", _I("  V R")) == "V R"
    assert lojas.nome_para_o_cliente("kia", _I("kia")) == "Kia"
    assert lojas.nome_para_o_cliente("kia", _I("Outra Loja")) == "Kia"
    assert lojas.nome_para_o_cliente("kia", None) == "Kia"
    assert lojas.nome_para_o_cliente("Marquezini", _I("mega")) == "Marquezini"
    assert lojas.nome_para_o_cliente("", _I("VR")) == ""


# ─────────────── apelido só com espaços ───────────────


@pytest.mark.asyncio
async def test_apelido_so_com_espacos_e_recusado_no_criar_e_no_editar(
    client, make_user, auth_as, db: AsyncSession
):
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.post("/api/companies", json={"razao_social": "X LTDA", "apelido": "   "})
    assert r.status_code == 422, r.text
    assert "Digite o nome da conta" in r.text
    r = await client.post("/api/companies", json={"razao_social": "X LTDA", "apelido": " Xis "})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    r = await client.patch(f"/api/companies/{cid}", json={"apelido": " \t "})
    assert r.status_code == 422, r.text
    assert "Digite o nome da conta" in r.text
    r = await client.patch(f"/api/companies/{cid}", json={"obs": "só a obs"})
    assert r.status_code == 200, r.text
    assert r.json()["apelido"] == "xis"


# ─────────────── a 0714 limpa as pontas como o servidor ───────────────


@pytest.mark.asyncio
async def test_0714_limpa_tab_e_espaco_nao_separavel_como_o_servidor(db):
    mod = _carregar()
    for bruto in ["\u00a0KFA\t", " VR ", "Dream 3\n", "\t\u00a0 Aguiar \u00a0", "kia"]:
        sql = "SELECT " + mod._limpo("CAST(:v AS text)")
        got = (await db.execute(text(sql), {"v": bruto})).scalar_one()
        assert got == bruto.strip().lower(), (bruto, got)
