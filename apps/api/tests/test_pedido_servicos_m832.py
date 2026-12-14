"""M-832 (parte A de 8 de "Devolução vai para Pedidos", 13/12/2026): Cadastros › Pedidos › Serviços.

Cobre:
- a migration 0633 (num schema rascunho, carregada do arquivo): cria `pedido_servicos` igual ao
  model, com o gatilho do Histórico, VAZIA e só criando (nenhum UPDATE/DELETE/ALTER em tabela de
  hoje); o downgrade recusa com serviço cadastrado e, vazia, apaga;
- /api/pedido-servicos: GET em A–Z com o Valor máximo, para quem vê as vizinhas
  (cadastro_produtos "view") e 403 para quem não vê; POST e DELETE/excluir-varios só
  administrador (quem tem cadastro_produtos "edit"/"delete" sem ser administrador: 403); sem PATCH;
- as regras: Nome obrigatório, até 120, sem repetir (sem diferenciar maiúscula); Valor máximo
  maior que zero e até 99.999.999,99 ("40,00", "1.500,00", número), mais de 2 casas recusado;
- excluir apaga de vez (um e a lixeira; a janela confere antes e mostra o máximo);
- services/pedido_manutencao: `servicos_do_cadastro` lê a tabela (A–Z, centro None, valor_maximo),
  `maximo_do_servico` e `frase_maximo`; a Manutenção (GET e PATCH) passa a usar o cadastro: o
  serviço daqui grava, o de fora é recusado; o que já foi lançado fica depois de excluir do
  cadastro;
- o Histórico: os nomes da tela, da rota, da tabela e da coluna.

A tabela nova não está no `_wipe` do conftest: a fixture daqui limpa. Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import re
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import nomes
from app.historico import sql as historico_sql
from app.models import Base, Devolution, PedidoServico, UserRole
from app.services import erp_acesso
from app.services import pedido_manutencao as pm
from app.services.plataformas import RESERVA_PLATAFORMAS
from app.services.pricing import linhas_do_cadastro_leitura as leitura

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0633_pedido_servicos.py"
ROTA = "/api/pedido-servicos"
MANUTENCAO = "/api/pedidos-venda/manutencao"
VER = {"cadastro_produtos": {"view": True}}


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0633_m832", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _limpar(db: AsyncSession) -> None:
    await db.execute(delete(PedidoServico))
    await db.commit()


@pytest_asyncio.fixture(autouse=True)
async def _limpa(db: AsyncSession):
    await _limpar(db)
    yield
    await _limpar(db)


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _incluir(client, nome: str, valor) -> dict:
    r = await client.post(ROTA, json={"nome": nome, "valor_maximo": valor})
    assert r.status_code == 201, r.text
    return r.json()


# ============================================================== migration 0633


def test_0633_so_cria_e_nasce_vazia():
    mod = _carregar()
    assert mod.revision == "0633_pedido_servicos"
    assert mod.TABELA == "pedido_servicos"
    fonte = _MIGRATION.read_text(encoding="utf-8")
    codigo = fonte.split('"""', 2)[2]  # sem o docstring (que explica o que NÃO faz)
    codigo = "\n".join(linha.split("#")[0] for linha in codigo.splitlines())
    subida = codigo.split("def downgrade")[0]
    assert not re.search(
        r"\bUPDATE\s+\S+\s+SET\b|\bDELETE\s+FROM\b|\bALTER\s+TABLE\b|\bDROP\s+(TABLE|COLUMN)\b"
        r"|reembolso_tipos|devolutions|op\.(alter|drop_column|add_column|bulk_insert)|\bINSERT\s+INTO\b",
        subida,
    ), "só cria a tabela nova, sem carga"
    # O único op.execute é o gatilho do Histórico.
    assert subida.count("op.execute(") == 1 and "CREATE TRIGGER historico_captura" in subida


async def _catalogo(db: AsyncSession, schema: str, tabela: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f'"{schema}".', "").replace(f"{schema}.", "") if s else s

    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default, "
                "numeric_precision, numeric_scale FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = :t ORDER BY column_name"
            ),
            {"s": schema, "t": tabela},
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
            {"s": schema, "t": tabela},
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = :s AND tablename = :t ORDER BY indexname"
            ),
            {"s": schema, "t": tabela},
        )
    ).all()
    return {
        "colunas": [(r[0], r[1], r[2], limpo(r[3]), r[4], r[5]) for r in colunas],
        "constraints": [(r[0], r[1], limpo(r[2])) for r in constraints],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


async def test_0633_cria_igual_ao_model_com_gatilho_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0633"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for comando in historico_sql.funcoes(rascunho):
        await db.execute(text(comando))
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    mod.SCHEMA = rascunho
    try:
        await (await db.connection()).run_sync(_rodar, "upgrade")
        await db.commit()
        feito = await _catalogo(db, rascunho, "pedido_servicos")
        assert feito["colunas"], "a migration não criou a tabela"
        assert feito == await _catalogo(db, modelo, "pedido_servicos")
        gatilho = (
            await db.execute(
                text(
                    "SELECT count(*) FROM pg_trigger WHERE tgname = 'historico_captura' "
                    f"AND tgrelid = '\"{rascunho}\".pedido_servicos'::regclass"
                )
            )
        ).scalar_one()
        assert gatilho == 1
        tabela = f'"{rascunho}".pedido_servicos'
        assert (await db.execute(text(f"SELECT count(*) FROM {tabela}"))).scalar_one() == 0
        await db.execute(text(f"INSERT INTO {tabela} (nome, valor_maximo) VALUES ('Limpeza', 40)"))
        await db.commit()
        # Único sem diferenciar maiúscula; nome vazio/longo, valor zero/negativo/enorme/vazio
        # não entram.
        for sql in (
            f"INSERT INTO {tabela} (nome, valor_maximo) VALUES ('LIMPEZA', 10)",
            f"INSERT INTO {tabela} (nome, valor_maximo) VALUES ('  ', 10)",
            f"INSERT INTO {tabela} (nome, valor_maximo) VALUES ('{'x' * 121}', 10)",
            f"INSERT INTO {tabela} (nome, valor_maximo) VALUES ('Zero', 0)",
            f"INSERT INTO {tabela} (nome, valor_maximo) VALUES ('Negativo', -1)",
            f"INSERT INTO {tabela} (nome, valor_maximo) VALUES ('Enorme', 100000000)",
            f"INSERT INTO {tabela} (nome) VALUES ('Sem valor')",
        ):
            with pytest.raises(Exception):  # noqa: B017, PT011
                async with db.begin_nested():
                    await db.execute(text(sql))
        await db.commit()
        # Com serviço cadastrado, o downgrade recusa e nada muda (não apaga dado).
        with pytest.raises(RuntimeError, match="apagaria dado"):
            await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.rollback()
        assert (await db.execute(text(f"SELECT count(*) FROM {tabela}"))).scalar_one() == 1
        await db.execute(text(f"DELETE FROM {tabela}"))
        await db.commit()
        await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.commit()
        existe = (await db.execute(text("SELECT to_regclass(:t)"), {"t": tabela})).scalar_one()
        assert existe is None
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ============================================================== a rota


async def test_comeca_vazio_inclui_e_lista_em_az(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    r = await client.get(ROTA)
    assert (r.status_code, r.json()) == (200, {"servicos": []}), "começa vazio, sem carga"

    troca = await _incluir(client, "Troca de película", "20,00")
    assert troca["nome"] == "Troca de película" and troca["valor_maximo"] == 20.0
    await _incluir(client, "  Limpeza   geral ", "40")
    await _incluir(client, "ajuste de tampa", 15.5)
    await _incluir(client, "Árvore de teste", "1.500,00")

    r = await client.get(ROTA)
    assert r.status_code == 200
    assert [(s["nome"], s["valor_maximo"]) for s in r.json()["servicos"]] == [
        ("ajuste de tampa", 15.5),
        ("Árvore de teste", 1500.0),
        ("Limpeza geral", 40.0),
        ("Troca de película", 20.0),
    ], "A–Z sem diferenciar maiúscula; espaços sobrando saem"
    linha = (
        await db.execute(select(PedidoServico).where(PedidoServico.nome == "Limpeza geral"))
    ).scalar_one()
    assert linha.valor_maximo == Decimal("40.00")


async def test_regras_do_nome_e_do_valor(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    await _incluir(client, "Limpeza", "40,00")

    async def recusa(corpo: dict) -> tuple[int, str]:
        r = await client.post(ROTA, json=corpo)
        d = r.json()["detail"]
        return r.status_code, d["code"] if isinstance(d, dict) else "pydantic"

    assert await recusa({"nome": "LIMPEZA", "valor_maximo": "10,00"}) == (409, "servico_ja_existe")
    r = await client.post(ROTA, json={"nome": " limpeza ", "valor_maximo": "10,00"})
    assert r.json()["detail"]["mensagem"] == "Já existe o serviço “Limpeza”."
    assert await recusa({"nome": "", "valor_maximo": "10,00"}) == (422, "nome_obrigatorio")
    assert await recusa({"nome": "   ", "valor_maximo": "10,00"}) == (422, "nome_obrigatorio")
    assert await recusa({"valor_maximo": "10,00"}) == (422, "nome_obrigatorio")
    assert await recusa({"nome": "x" * 121, "valor_maximo": "10,00"}) == (422, "nome_longo")
    assert (
        await client.post(ROTA, json={"nome": "y" * 120, "valor_maximo": "1"})
    ).status_code == 201
    for ruim in (
        "0",
        "0,00",
        "-1,00",
        -5,
        0,
        "abc",
        "",
        None,
        "100.000.000,00",
        100000000,
        "40,005",
        40.005,
        "1,2,3",
        True,
        "NaN",
    ):
        assert await recusa({"nome": f"Serviço {ruim!r}", "valor_maximo": ruim}) == (
            422,
            "valor_invalido",
        ), ruim
    r = await client.post(ROTA, json={"nome": "Outro", "valor_maximo": "0"})
    assert r.json()["detail"]["mensagem"] == (
        "Valor máximo inválido: use um valor maior que zero, ex.: 40,00."
    )
    for bom, esperado in (
        ("99.999.999,99", 99999999.99),
        ("R$ 7,5", 7.5),
        ("12.34", 12.34),
        (3, 3.0),
    ):
        r = await client.post(ROTA, json={"nome": f"Bom {bom}", "valor_maximo": bom})
        assert (r.status_code, r.json()["valor_maximo"]) == (201, esperado), bom
    n = (await db.execute(select(PedidoServico))).scalars().all()
    assert len(n) == 6, "só os 6 bons entraram"


async def test_quem_ve_e_quem_grava(client, db, make_user, auth_as):
    admin = await _admin(make_user, auth_as)
    s = await _incluir(client, "Limpeza", "40,00")
    del admin

    # Quem vê as vizinhas (cadastro_produtos "view"): lê; não inclui nem exclui (só administrador).
    ve = await make_user(
        permissions={"cadastro_produtos": {"view": True, "edit": True, "delete": True}}
    )
    auth_as(ve)
    r = await client.get(ROTA)
    assert (r.status_code, [x["nome"] for x in r.json()["servicos"]]) == (200, ["Limpeza"])
    r = await client.post(ROTA, json={"nome": "Nova", "valor_maximo": "1"})
    assert r.status_code == 403
    assert (await client.delete(f"{ROTA}/{s['id']}")).status_code == 403
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [s["id"]]})
    assert r.status_code == 403
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [s["id"]], "so_conferir": True})
    assert r.status_code == 403
    # Sem a permissão das vizinhas: nem lê.
    nao = await make_user(permissions={"cadastro": {"view": True}, "erp_pedidos": {"view": True}})
    auth_as(nao)
    r = await client.get(ROTA)
    assert r.status_code == 403
    assert r.json()["detail"] == {
        "code": "forbidden",
        "resource": "cadastro_produtos",
        "action": "view",
    }
    # Sem PATCH (a tela não edita).
    admin2 = await make_user(role=UserRole.ADMIN)
    auth_as(admin2)
    r = await client.patch(f"{ROTA}/{s['id']}", json={"nome": "Outro"})
    assert r.status_code == 405
    assert len((await db.execute(select(PedidoServico))).scalars().all()) == 1


async def test_excluir_um_e_a_lixeira_apagam_de_vez(client, db, make_user, auth_as):
    await _admin(make_user, auth_as)
    a = await _incluir(client, "Limpeza", "40,00")
    b = await _incluir(client, "Troca de película", "1.234,50")
    c = await _incluir(client, "Troca de tela", "300")

    r = await client.delete(f"{ROTA}/{a['id']}")
    assert r.status_code == 204
    r = await client.delete(f"{ROTA}/{a['id']}")
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "servico_nao_encontrado")

    # A janela confere antes (só lê) e mostra o máximo de cada um.
    r = await client.post(
        f"{ROTA}/excluir-varios", json={"ids": [b["id"], c["id"]], "so_conferir": True}
    )
    assert r.status_code == 200, r.text
    assert r.json()["detalhes"] == {b["id"]: "máximo R$ 1.234,50", c["id"]: "máximo R$ 300,00"}
    assert len((await db.execute(select(PedidoServico))).scalars().all()) == 2

    falso = str(uuid4())
    r = await client.post(f"{ROTA}/excluir-varios", json={"ids": [b["id"], c["id"], falso]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert sorted(corpo["excluidos"]) == sorted([b["id"], c["id"]])
    assert [x["id"] for x in corpo["recusados"]] == [falso]
    assert (await client.get(ROTA)).json() == {"servicos": []}


# ============================================================== o serviço (quem lê o cadastro)


async def test_servicos_do_cadastro_le_a_tabela(db):
    assert await pm.servicos_do_cadastro(db) == [], "cadastro vazio = lista vazia, como antes"
    db.add_all(
        [
            PedidoServico(nome="Troca de película", valor_maximo=Decimal("20")),
            PedidoServico(nome="limpeza", valor_maximo=Decimal("40.00")),
            PedidoServico(nome="Ajuste", valor_maximo=Decimal("1500.5")),
        ]
    )
    await db.commit()
    servicos = await pm.servicos_do_cadastro(db)
    assert servicos == [
        pm.ServicoDoCadastro("Ajuste", None, Decimal("1500.50")),
        pm.ServicoDoCadastro("limpeza", None, Decimal("40.00")),
        pm.ServicoDoCadastro("Troca de película", None, Decimal("20.00")),
    ]
    # Sem centro: vale para toda peça (com ou sem centro de custo).
    assert pm.servicos_do_centro(servicos, "Celular") == ["Ajuste", "limpeza", "Troca de película"]
    assert pm.servicos_do_centro(servicos, None) == ["Ajuste", "limpeza", "Troca de película"]
    assert pm.maximo_do_servico(servicos, " LIMPEZA ") == Decimal("40.00")
    assert pm.maximo_do_servico(servicos, "Polimento") is None
    assert pm.maximo_do_servico(servicos, "") is None
    assert pm.maximo_do_servico(servicos, None) is None
    assert pm.frase_maximo("Limpeza", Decimal("40")) == "Limpeza: máximo R$ 40,00"
    assert pm.frase_maximo("Ajuste", 1500.5) == "Ajuste: máximo R$ 1.500,50"
    assert pm.frase_maximo("X", Decimal("99999999.99")) == "X: máximo R$ 99.999.999,99"
    # Quem monta à mão com 2 campos (os testes de antes) continua valendo.
    assert pm.ServicoDoCadastro("Troca de tela", "Celular").valor_maximo is None


# ============================================================== a Manutenção usa o cadastro


@pytest.fixture
def _manutencao(monkeypatch):
    """O Estoque (CSV do ERP) e o cadastro de Plataformas de mentira, como no teste da
    Manutenção."""
    csv = "Código;Descrição;Tipo;Situação;Custo inicial\ndg010.pi;Uranyx F105;simple;active;1720,00"

    async def _buscar(transport=None):
        return csv

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _buscar)
    from app.routers import pedido_manutencao as rota

    async def _ler(session=None):
        return [dict(p) for p in RESERVA_PLATAFORMAS]

    monkeypatch.setattr(rota, "plataformas_do_cadastro", _ler)


async def test_a_manutencao_le_o_cadastro_e_recusa_o_de_fora(
    client, db, make_user, auth_as, monkeypatch, _manutencao
):
    harry = await make_user(role=UserRole.ADMIN, email=f"harry-{uuid4().hex[:6]}@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({harry.email}))
    auth_as(harry)
    lanc = Devolution(
        conta="Shopee ATV",
        condicao_produto="Manutenção",
        quantidade=1,
        pedido_bling="913800",
        sku="dg010.pi",
    )
    db.add(lanc)
    await db.commit()
    url = f"{MANUTENCAO}/{lanc.id}"

    # Cadastro vazio = lista vazia e nenhum serviço aceito, como hoje.
    assert (await client.get(MANUTENCAO)).json()["servicos"] == []
    limpeza = {"servicos": [{"nome": "Limpeza", "valor": 30}]}
    r = await client.patch(url, json=limpeza)
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "servico_fora_do_cadastro")

    await _incluir(client, "Troca de película", "20,00")
    await _incluir(client, "Limpeza", "40,00")
    # M-838 (parte F): o GET manda o Valor máximo de cada serviço, A–Z.
    assert (await client.get(MANUTENCAO)).json()["servicos"] == [
        {"nome": "Limpeza", "valor_maximo": 40.0},
        {"nome": "Troca de película", "valor_maximo": 20.0},
    ]
    r = await client.patch(url, json=limpeza)
    assert (r.status_code, r.json()["servico"]) == (200, "Limpeza")
    r = await client.patch(url, json={"servicos": [{"nome": "Polimento", "valor": 10}]})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "servico_fora_do_cadastro")
    r = await client.patch(url, json={"servicos": [{"nome": "Limpeza", "valor": 50}]})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "acima_do_maximo")

    # Excluir do cadastro não mexe no que já foi lançado (o nome fica na peça).
    so = (
        await db.execute(select(PedidoServico).where(PedidoServico.nome == "Limpeza"))
    ).scalar_one()
    assert (await client.delete(f"{ROTA}/{so.id}")).status_code == 204
    await db.refresh(lanc)
    assert lanc.servico == "Limpeza"
    # O nome que já está no lançamento continua aceito com o valor dele (só o NOVO tem de ser
    # daqui); outro valor para o nome que saiu do cadastro, não.
    r = await client.patch(url, json=limpeza)
    assert (r.status_code, r.json()["servico"]) == (200, "Limpeza")
    r = await client.patch(url, json={"servicos": [{"nome": "Limpeza", "valor": 35}]})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "servico_fora_do_cadastro")


# ============================================================== o Histórico


def test_nomes_no_historico():
    assert nomes.tela_da_pagina("/cadastros/pedidos-servicos") == "Cadastros › Pedidos › Serviços"
    assert nomes.tela_da_pagina("/cadastros/pedidos-reembolso") == "Cadastros › Pedidos › Reembolso"
    assert nomes.tela_da_api("/api/pedido-servicos") == "Cadastros › Pedidos › Serviços"
    assert (
        nomes.tela_da_api("/api/pedido-servicos/excluir-varios") == "Cadastros › Pedidos › Serviços"
    )
    assert nomes.nome_tabela("pedido_servicos") == "Serviço (Cadastros › Pedidos › Serviços)"
    assert nomes.nome_campo("valor_maximo", "pedido_servicos") == "Valor máximo"
