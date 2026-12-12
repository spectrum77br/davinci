"""M-788 e M-790 (Prévia 145, 11/12/2026): Cadastros › Marketing › Tipos e Insumos, o aviso de
vencimento dos insumos e a passagem das contas da Pagar para Insumos.

Cobre:
- a migration 0620 (num schema rascunho, carregada do arquivo): cria as duas tabelas iguais ao
  model, com Domínio, IA e Servidor, o gatilho do Histórico nas duas, e só cria (nenhum UPDATE ou
  DELETE); o downgrade apaga;
- /api/marketing-tipos: A–Z com o uso, incluir, nome único sem diferenciar maiúscula, renomear,
  excluir de vez, tipo em uso recusado ("2 insumos usam este tipo.", um ou na lixeira, e a janela
  mostra a recusa antes);
- /api/marketing-insumos: incluir (Tipo e Nome obrigatórios, nome repete, valor vazio/zero/negativo,
  Obs com as quebras de linha, até 2000), A–Z pelo nome e empate pelo vencimento, com o nome do
  Tipo; editar (Tipo e Nome não se apagam); excluir de vez (um e a lixeira); vencendo-count;
- só administrador em tudo;
- o robô das 08:05 (faturas_vencimento_scan): um alerta por insumo que vence hoje ou amanhã, chave
  "insumo_venc:", título "Insumo vencendo: …", Tipo "Insumo" no sino, o texto não é trocado pelo da
  Pagar; sem conta a pagar no período os insumos ainda são avisados; a Pagar continua igual;
- o Histórico: os nomes das telas e das tabelas;
- M-790: o plano (quem passa e quem fica, com o motivo) e o roteiro de verdade (simula sem gravar;
  com --gravar só grava se bater com o esperado; mesmo id; conta apagada só depois do insumo;
  evento do Sistema no Histórico com os dois lados).

As tabelas novas não estão no `_wipe` do conftest (arquivo de outros): a fixture daqui limpa.
Só dados FALSOS.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import re
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.historico import nomes
from app.historico import sql as historico_sql
from app.models import (
    Alert,
    AlertSeverity,
    AlertType,
    Base,
    HistoricoAlteracao,
    HistoricoEvento,
    Reembolso,
    UserRole,
)
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroConta
from app.models.marketing_insumos import MarketingInsumo, MarketingTipo
from app.services import alertas_cerca
from app.services import insumos_da_pagar as m790

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0620_marketing_tipos_insumos.py"
TIPOS = "/api/marketing-tipos"
INSUMOS = "/api/marketing-insumos"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0620_m788", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _limpar(db: AsyncSession) -> None:
    await db.execute(delete(MarketingInsumo))
    await db.execute(delete(MarketingTipo))
    await db.execute(delete(Alert).where(Alert.dedupe_key.like("insumo_venc:%")))
    await db.commit()


@pytest_asyncio.fixture(autouse=True)
async def _limpa(db: AsyncSession):
    await _limpar(db)
    yield
    await _limpar(db)


async def _tres_tipos(db: AsyncSession) -> dict[str, UUID]:
    """Os 3 com que o cadastro nasce (a migration), aqui pelo model."""
    ids = {}
    for nome in ("Domínio", "IA", "Servidor"):
        t = MarketingTipo(nome=nome)
        db.add(t)
        await db.flush()
        ids[nome] = t.id
    await db.commit()
    return ids


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


# ============================================================== migration 0620


def test_0620_so_cria_e_nasce_com_os_tres():
    mod = _carregar()
    assert mod.revision == "0620_marketing_tipos_insumos"
    assert mod.TIPOS_INICIAIS == ("Domínio", "IA", "Servidor")
    assert (mod.TIPOS, mod.INSUMOS) == ("marketing_tipos", "marketing_insumos")
    fonte = _MIGRATION.read_text(encoding="utf-8")
    codigo = fonte.split('"""', 2)[2]  # sem o docstring (que explica o que NÃO faz)
    codigo = "\n".join(linha.split("#")[0] for linha in codigo.splitlines())
    # Nenhum comando que mude dado ou tabela de hoje (o "INSERT OR UPDATE OR DELETE" do gatilho
    # é só quando ele dispara).
    assert not re.search(
        r"\bUPDATE\s+\S+\s+SET\b|\bDELETE\s+FROM\b|\bALTER\s+TABLE\b|\bDROP\s+(TABLE|COLUMN)\b"
        r"|financeiro_contas|faturas|op\.(alter|drop_column|add_column)",
        codigo.split("def downgrade")[0],
    )
    # O único op.execute é o gatilho do Histórico.
    assert codigo.count("op.execute(") == 1 and "CREATE TRIGGER historico_captura" in codigo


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


async def test_0620_cria_igual_ao_model_com_gatilho_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0620"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # As funções do Histórico (o gatilho da migration aponta para elas).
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
        for tabela in ("marketing_tipos", "marketing_insumos"):
            feito = await _catalogo(db, rascunho, tabela)
            assert feito["colunas"], f"a migration não criou {tabela}"
            assert feito == await _catalogo(db, modelo, tabela), tabela
            gatilho = (
                await db.execute(
                    text(
                        "SELECT count(*) FROM pg_trigger WHERE tgname = 'historico_captura' "
                        f"AND tgrelid = '\"{rascunho}\".{tabela}'::regclass"
                    )
                )
            ).scalar_one()
            assert gatilho == 1, tabela
        restricoes = (await _catalogo(db, rascunho, "marketing_insumos"))["constraints"]
        fk = {c[0]: c[2] for c in restricoes}
        assert "ON DELETE RESTRICT" in fk["fk_marketing_insumos_tipo_id_marketing_tipos"]
        tipos = (
            (await db.execute(text(f'SELECT nome FROM "{rascunho}".marketing_tipos ORDER BY nome')))
            .scalars()
            .all()
        )
        assert tipos == ["Domínio", "IA", "Servidor"]
        # Único sem diferenciar maiúscula; nome vazio não entra; insumo sem tipo não entra.
        for sql in (
            f"INSERT INTO \"{rascunho}\".marketing_tipos (nome) VALUES ('ia')",
            f"INSERT INTO \"{rascunho}\".marketing_tipos (nome) VALUES ('  ')",
            f"INSERT INTO \"{rascunho}\".marketing_insumos (nome) VALUES ('x')",
        ):
            with pytest.raises(Exception):  # noqa: B017, PT011
                async with db.begin_nested():
                    await db.execute(text(sql))
        vazia = f'SELECT count(*) FROM "{rascunho}".marketing_insumos'
        assert (await db.execute(text(vazia))).scalar_one() == 0
        await db.commit()

        # Com insumo cadastrado, o downgrade recusa e nada muda (não apaga dado).
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".marketing_insumos (tipo_id, nome) '
                f"SELECT id, 'hostinguer' FROM \"{rascunho}\".marketing_tipos LIMIT 1"
            )
        )
        await db.commit()
        with pytest.raises(RuntimeError, match="apagaria dado"):
            await (await db.connection()).run_sync(_rodar, "downgrade")
        assert (await db.execute(text(vazia))).scalar_one() == 1
        await db.execute(text(f'DELETE FROM "{rascunho}".marketing_insumos'))
        await db.commit()

        await (await db.connection()).run_sync(_rodar, "downgrade")
        await db.commit()
        for tabela in ("marketing_tipos", "marketing_insumos"):
            existe = (
                await db.execute(text("SELECT to_regclass(:t)"), {"t": f'"{rascunho}".{tabela}'})
            ).scalar_one()
            assert existe is None, tabela
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ============================================================== Tipos


async def test_tipos_listar_incluir_renomear_e_unico(client, db, make_user, auth_as):
    ids = await _tres_tipos(db)
    await _admin(make_user, auth_as)

    r = await client.get(TIPOS)
    assert r.status_code == 200, r.text
    assert [(t["nome"], t["insumos"]) for t in r.json()] == [
        ("Domínio", 0),
        ("IA", 0),
        ("Servidor", 0),
    ]

    r = await client.post(TIPOS, json={"nome": "  Banco de imagens  "})
    assert r.status_code == 201, r.text
    novo = r.json()
    assert novo["nome"] == "Banco de imagens"
    assert [t["nome"] for t in (await client.get(TIPOS)).json()] == [
        "Banco de imagens",
        "Domínio",
        "IA",
        "Servidor",
    ], "A–Z"

    # Único sem diferenciar maiúscula (a frase leva o nome que já está lá).
    r = await client.post(TIPOS, json={"nome": "ia"})
    assert r.status_code == 409 and r.json()["detail"] == {
        "code": "tipo_ja_existe",
        "mensagem": "Já existe o tipo “IA”.",
    }
    # Nome vazio, longo demais ou campo a mais: recusado.
    for corpo in ({"nome": "  "}, {"nome": "x" * 61}, {}, {"nome": "Y", "ativo": False}):
        assert (await client.post(TIPOS, json=corpo)).status_code == 422, corpo
    assert (await client.post(TIPOS, json={"nome": "x" * 60})).status_code == 201

    # Renomear: muda só o nome; para o nome de outro, recusado; o próprio nome em outra caixa vale.
    r = await client.patch(f"{TIPOS}/{ids['IA']}", json={"nome": "Inteligência artificial"})
    assert r.status_code == 200 and r.json()["nome"] == "Inteligência artificial"
    r = await client.patch(f"{TIPOS}/{ids['IA']}", json={"nome": "SERVIDOR"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "tipo_ja_existe"
    r = await client.patch(f"{TIPOS}/{ids['Servidor']}", json={"nome": "servidor"})
    assert r.status_code == 200 and r.json()["nome"] == "servidor"
    assert (await client.patch(f"{TIPOS}/{uuid4()}", json={"nome": "Z"})).status_code == 404


async def test_tipo_em_uso_nao_sai(client, db, make_user, auth_as):
    ids = await _tres_tipos(db)
    db.add_all(
        [
            MarketingInsumo(tipo_id=ids["Domínio"], nome="hostinguer"),
            MarketingInsumo(tipo_id=ids["Domínio"], nome="hostinguer"),
            MarketingInsumo(tipo_id=ids["IA"], nome="canva"),
        ]
    )
    await db.commit()
    await _admin(make_user, auth_as)

    uso = {t["nome"]: t["insumos"] for t in (await client.get(TIPOS)).json()}
    assert uso == {"Domínio": 2, "IA": 1, "Servidor": 0}

    # Um só: recusado, dizendo quantos insumos usam.
    r = await client.delete(f"{TIPOS}/{ids['Domínio']}")
    assert r.status_code == 409 and r.json()["detail"] == {
        "code": "tipo_em_uso",
        "mensagem": "2 insumos usam este tipo.",
    }
    r = await client.delete(f"{TIPOS}/{ids['IA']}")
    assert r.json()["detail"]["mensagem"] == "1 insumo usa este tipo."

    # A janela da lixeira mostra a recusa antes (só conferir: nada sai).
    todos = [str(ids[n]) for n in ("Domínio", "IA", "Servidor")]
    r = await client.post(f"{TIPOS}/excluir-varios", json={"ids": todos, "so_conferir": True})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["detalhes"] == {str(ids["Servidor"]): "sem uso"}
    assert {x["id"]: x["motivo"] for x in corpo["recusados"]} == {
        str(ids["Domínio"]): "2 insumos usam este tipo.",
        str(ids["IA"]): "1 insumo usa este tipo.",
    }
    assert (await db.execute(select(func.count()).select_from(MarketingTipo))).scalar_one() == 3

    # A lixeira: o sem uso sai DE VEZ; os usados ficam, com o motivo.
    r = await client.post(f"{TIPOS}/excluir-varios", json={"ids": todos})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [str(ids["Servidor"])]
    assert sorted(x["motivo"] for x in corpo["recusados"]) == [
        "1 insumo usa este tipo.",
        "2 insumos usam este tipo.",
    ]
    nomes_ = (await db.execute(text("SELECT nome FROM marketing_tipos ORDER BY nome"))).scalars()
    assert list(nomes_) == ["Domínio", "IA"], "apagado de vez (não desligado)"

    # Sem uso, o DELETE de um apaga.
    await db.execute(delete(MarketingInsumo).where(MarketingInsumo.tipo_id == ids["IA"]))
    await db.commit()
    assert (await client.delete(f"{TIPOS}/{ids['IA']}")).status_code == 204
    assert (await client.delete(f"{TIPOS}/{ids['IA']}")).status_code == 404


# ============================================================== Insumos


async def test_insumos_incluir_listar_editar_excluir(client, db, make_user, auth_as):
    ids = await _tres_tipos(db)
    await _admin(make_user, auth_as)
    dom, ia, srv = (str(ids[n]) for n in ("Domínio", "IA", "Servidor"))

    r = await client.post(
        INSUMOS,
        json={
            "tipo_id": dom,
            "nome": "  hostinguer ",
            "vencimento": "2027-01-02",
            "valor": "674.97",
            "obs": "  a.com.br\nsegunda linha  ",
        },
    )
    assert r.status_code == 201, r.text
    h1 = r.json()
    assert (h1["tipo"], h1["nome"], h1["vencimento"], h1["obs"]) == (
        "Domínio",
        "hostinguer",
        "2027-01-02",
        "a.com.br\nsegunda linha",
    )
    assert Decimal(h1["valor"]) == Decimal("674.97")
    # O nome repete (a hostinguer tem 10); valor vazio, zero e negativo valem; sem vencimento vale.
    for corpo in (
        {"tipo_id": dom, "nome": "hostinguer", "vencimento": "2026-12-18"},
        {"tipo_id": ia, "nome": "canva", "valor": "0"},
        {"tipo_id": srv, "nome": "tuta", "valor": "-14.10", "vencimento": "2026-12-04"},
    ):
        r = await client.post(INSUMOS, json=corpo)
        assert r.status_code == 201, (corpo, r.text)
    # Sem Tipo, Tipo que não existe, sem Nome, Obs longa, campo a mais: recusados.
    for corpo, codigo in (
        ({"nome": "x"}, 422),
        ({"tipo_id": str(uuid4()), "nome": "x"}, 422),
        ({"tipo_id": dom}, 422),
        ({"tipo_id": dom, "nome": "  "}, 422),
        ({"tipo_id": dom, "nome": "x", "obs": "o" * 2001}, 422),
        ({"tipo_id": dom, "nome": "x", "valor": "1.234"}, 422),
        ({"tipo_id": dom, "nome": "x", "fornecedor": "y"}, 422),
    ):
        r = await client.post(INSUMOS, json=corpo)
        assert r.status_code == codigo, (corpo, r.text)
    r = await client.post(INSUMOS, json={"tipo_id": str(uuid4()), "nome": "x"})
    assert r.json()["detail"]["mensagem"] == "Escolha um Tipo do cadastro."
    assert (
        await client.post(INSUMOS, json={"tipo_id": dom, "nome": "x", "obs": "o" * 2000})
    ).status_code == 201

    # A–Z pelo nome; empate pelo vencimento (sem vencimento por último); com o nome do Tipo.
    lista = (await client.get(INSUMOS)).json()
    assert [(x["nome"], x["vencimento"], x["tipo"]) for x in lista] == [
        ("canva", None, "IA"),
        ("hostinguer", "2026-12-18", "Domínio"),
        ("hostinguer", "2027-01-02", "Domínio"),
        ("tuta", "2026-12-04", "Servidor"),
        ("x", None, "Domínio"),
    ]
    assert [x["valor"] for x in lista if x["nome"] == "tuta"] == ["-14.10"]

    # Editar: só o que vem; Tipo e Nome não se apagam; o Tipo tem de existir.
    r = await client.patch(f"{INSUMOS}/{h1['id']}", json={"tipo_id": srv, "valor": None})
    assert r.status_code == 200, r.text
    assert (r.json()["tipo"], r.json()["valor"], r.json()["obs"]) == (
        "Servidor",
        None,
        "a.com.br\nsegunda linha",
    )
    for corpo in ({"tipo_id": None}, {"nome": None}, {"nome": " "}, {"tipo_id": str(uuid4())}):
        assert (await client.patch(f"{INSUMOS}/{h1['id']}", json=corpo)).status_code == 422, corpo
    r = await client.patch(f"{INSUMOS}/{h1['id']}", json={"obs": "", "vencimento": None})
    assert (r.json()["obs"], r.json()["vencimento"]) == (None, None)
    assert (await client.patch(f"{INSUMOS}/{uuid4()}", json={"nome": "z"})).status_code == 404

    # Excluir: de vez, um e a lixeira.
    assert (await client.delete(f"{INSUMOS}/{h1['id']}")).status_code == 204
    assert (await client.delete(f"{INSUMOS}/{h1['id']}")).status_code == 404
    resto = [x["id"] for x in (await client.get(INSUMOS)).json()]
    r = await client.post(f"{INSUMOS}/excluir-varios", json={"ids": [*resto[:2], str(uuid4())]})
    assert r.status_code == 200, r.text
    assert sorted(r.json()["excluidos"]) == sorted(resto[:2])
    assert len(r.json()["recusados"]) == 1
    assert (await db.execute(select(func.count()).select_from(MarketingInsumo))).scalar_one() == 2


async def test_vencendo_count(client, db, make_user, auth_as):
    ids = await _tres_tipos(db)
    # O "hoje" do Brasil (o servidor roda em UTC; das 21h à meia-noite o UTC já é amanhã).
    hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    for nome, venc in (
        ("vencido", hoje - timedelta(days=30)),
        ("hoje", hoje),
        ("amanha", hoje + timedelta(days=1)),
        ("depois", hoje + timedelta(days=2)),
        ("sem", None),
    ):
        db.add(MarketingInsumo(tipo_id=ids["IA"], nome=nome, vencimento=venc))
    await db.commit()
    await _admin(make_user, auth_as)
    r = await client.get(f"{INSUMOS}/vencendo-count")
    assert r.status_code == 200 and r.json() == {"count": 3}, "vencido, hoje e amanhã"


async def test_so_administrador(client, db, make_user, auth_as):
    ids = await _tres_tipos(db)
    i = MarketingInsumo(tipo_id=ids["IA"], nome="canva")
    db.add(i)
    await db.commit()
    tudo = {"view": True, "edit": True, "delete": True}
    u = await make_user(
        role=UserRole.USER,
        permissions={"marcas": tudo, "redes_sociais": tudo, "cadastro_produtos": tudo},
    )
    auth_as(u)
    tid, iid = str(ids["IA"]), str(i.id)
    for metodo, url, corpo in (
        ("GET", TIPOS, None),
        ("POST", TIPOS, {"nome": "Novo"}),
        ("PATCH", f"{TIPOS}/{tid}", {"nome": "Z"}),
        ("DELETE", f"{TIPOS}/{tid}", None),
        ("POST", f"{TIPOS}/excluir-varios", {"ids": [tid]}),
        ("GET", INSUMOS, None),
        ("GET", f"{INSUMOS}/vencendo-count", None),
        ("POST", INSUMOS, {"tipo_id": tid, "nome": "x"}),
        ("PATCH", f"{INSUMOS}/{iid}", {"nome": "z"}),
        ("DELETE", f"{INSUMOS}/{iid}", None),
        ("POST", f"{INSUMOS}/excluir-varios", {"ids": [iid]}),
    ):
        r = await client.request(metodo, url, json=corpo)
        assert r.status_code == 403, (metodo, url, r.status_code)
    assert (await db.execute(select(func.count()).select_from(MarketingInsumo))).scalar_one() == 1


# ============================================================== o sino (robô das 08:05)


async def test_robo_avisa_insumo_vencendo_mesmo_sem_conta(client, db, make_user, auth_as):
    from app.worker import faturas_vencimento_scan

    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(Alert).where(Alert.dedupe_key.like("fatura_venc:%")))
    await db.commit()
    ids = await _tres_tipos(db)
    hoje = datetime.now(UTC).date()
    insumos = {}
    for nome, tipo, venc in (
        ("hostinguer", "Domínio", hoje),
        ("canva", "IA", hoje + timedelta(days=1)),
        ("tuta", "Servidor", hoje - timedelta(days=7)),  # já vencido: não avisa de novo
        ("mega", "Servidor", hoje + timedelta(days=2)),
        ("vurtr", "Servidor", None),
    ):
        i = MarketingInsumo(tipo_id=ids[tipo], nome=nome, vencimento=venc)
        db.add(i)
        await db.flush()
        insumos[nome] = i
    await db.commit()

    # Nenhuma conta a pagar no período: os insumos ainda são avisados (o "return" não os pula).
    await faturas_vencimento_scan({})
    await faturas_vencimento_scan({})
    alertas = (await db.scalars(select(Alert).where(Alert.dedupe_key.like("insumo_venc:%")))).all()
    esperado = {
        f"insumo_venc:{insumos['hostinguer'].id}:{hoje.isoformat()}": (
            f"Insumo vencendo: hostinguer · Domínio · {hoje.strftime('%d/%m/%Y')}"
        ),
        f"insumo_venc:{insumos['canva'].id}:{(hoje + timedelta(days=1)).isoformat()}": (
            f"Insumo vencendo: canva · IA · {(hoje + timedelta(days=1)).strftime('%d/%m/%Y')}"
        ),
    }
    assert {a.dedupe_key: a.title for a in alertas} == esperado, "um por insumo e vencimento"
    assert {a.message for a in alertas} == {"Consulte em Cadastros › Marketing › Insumos."}
    assert {a.escopo for a in alertas} == {"adm"}
    assert not any(k.startswith("fatura_venc:") for k in esperado)

    # No sino: o texto fica (não vira o da Pagar) e o Tipo é "Insumo".
    await _admin(make_user, auth_as)
    r = await client.get("/api/alerts")
    assert r.status_code == 200, r.text
    corpo = r.json()
    itens = corpo["items"] if isinstance(corpo, dict) else corpo
    meus = [x for x in itens if x["title"].startswith("Insumo vencendo:")]
    assert sorted(x["title"] for x in meus) == sorted(esperado.values())
    assert {x["tipo"] for x in meus} == {"Insumo"}
    assert {x["message"] for x in meus} == {"Consulte em Cadastros › Marketing › Insumos."}
    assert alertas_cerca.tipo_do_alerta("generic", "insumo_venc:x:2026-12-12") == "Insumo"
    assert alertas_cerca.tipo_do_alerta("generic", "fatura_venc:x:2026-12-12") == "Fatura"


async def test_robo_da_pagar_continua_igual(db):
    """A conta a pagar segue com a chave, o título e o texto de sempre, ao lado dos insumos."""
    from app.worker import faturas_vencimento_scan

    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(Alert).where(Alert.dedupe_key.like("fatura_venc:%")))
    forn = FinanceiroAgente(papel="fornecedor", nome="company hero")
    db.add(forn)
    await db.flush()
    hoje = datetime.now(UTC).date()
    conta = FinanceiroConta(tipo="pagar", agente_id=forn.id, vencimento=hoje)
    db.add(conta)
    await db.commit()
    await faturas_vencimento_scan({})
    (a,) = (await db.scalars(select(Alert).where(Alert.dedupe_key.like("fatura_venc:%")))).all()
    assert (a.dedupe_key, a.title, a.message) == (
        f"fatura_venc:{conta.id}:{hoje.isoformat()}",
        alertas_cerca.TITULO_VENCIMENTO,
        alertas_cerca.MENSAGEM_VENCIMENTO,
    )
    assert (
        await db.scalars(select(Alert).where(Alert.dedupe_key.like("insumo_venc:%")))
    ).all() == []
    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(FinanceiroAgente))
    await db.commit()


async def test_robo_nao_repete_o_aviso_da_conta_que_virou_insumo(db):
    """M-790: o insumo tem o MESMO id da conta; avisado como conta para o mesmo vencimento, não é
    avisado de novo como insumo. Outro vencimento (ou outro insumo) avisa normalmente."""
    from app.worker import faturas_vencimento_scan

    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(Alert).where(Alert.dedupe_key.like("fatura_venc:%")))
    await db.commit()
    ids = await _tres_tipos(db)
    hoje = datetime.now(UTC).date()
    virou = MarketingInsumo(tipo_id=ids["Domínio"], nome="hostinguer", vencimento=hoje)
    outro = MarketingInsumo(tipo_id=ids["IA"], nome="canva", vencimento=hoje)
    db.add_all([virou, outro])
    await db.flush()
    db.add(
        Alert(
            type=AlertType.GENERIC,
            severity=AlertSeverity.WARNING,
            title=alertas_cerca.TITULO_VENCIMENTO,
            message=alertas_cerca.MENSAGEM_VENCIMENTO,
            payload={},
            dedupe_key=f"fatura_venc:{virou.id}:{hoje.isoformat()}",
            escopo="adm",
        )
    )
    await db.commit()
    await faturas_vencimento_scan({})
    chaves = set(
        (
            await db.scalars(select(Alert.dedupe_key).where(Alert.dedupe_key.like("insumo_venc:%")))
        ).all()
    )
    assert chaves == {f"insumo_venc:{outro.id}:{hoje.isoformat()}"}
    await db.execute(delete(Alert).where(Alert.dedupe_key.like("fatura_venc:%")))
    await db.commit()


async def test_robo_falha_dos_insumos_nao_derruba_a_pagar(db, monkeypatch):
    """Os insumos vão numa transação própria: se a parte deles falhar (ex.: a tabela ainda não
    existe), os avisos da Pagar já ficaram gravados."""
    import app.worker as worker

    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(Alert).where(Alert.dedupe_key.like("fatura_venc:%")))
    forn = FinanceiroAgente(papel="fornecedor", nome="company hero")
    db.add(forn)
    await db.flush()
    hoje = datetime.now(UTC).date()
    conta = FinanceiroConta(tipo="pagar", agente_id=forn.id, vencimento=hoje)
    db.add(conta)
    await db.commit()
    monkeypatch.setattr(worker, "MarketingInsumo", None)  # a consulta dos insumos quebra
    await worker.faturas_vencimento_scan({})
    chaves = (
        await db.scalars(select(Alert.dedupe_key).where(Alert.dedupe_key.like("fatura_venc:%")))
    ).all()
    assert chaves == [f"fatura_venc:{conta.id}:{hoje.isoformat()}"]
    await db.execute(delete(Alert).where(Alert.dedupe_key.like("fatura_venc:%")))
    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(FinanceiroAgente))
    await db.commit()


# ============================================================== Histórico


def test_nomes_no_historico():
    assert nomes.tela_da_pagina("/cadastros/marketing-insumos") == "Cadastros › Marketing › Insumos"
    assert nomes.tela_da_pagina("/cadastros/marketing-tipos") == "Cadastros › Marketing › Tipos"
    assert nomes.tela_da_api("/api/marketing-insumos") == "Cadastros › Marketing › Insumos"
    assert nomes.tela_da_api("/api/marketing-insumos/abc") == "Cadastros › Marketing › Insumos"
    assert (
        nomes.tela_da_api("/api/marketing-tipos/excluir-varios") == "Cadastros › Marketing › Tipos"
    )
    # As rotas de /api/marketing de hoje continuam "Marketing".
    assert nomes.tela_da_api("/api/marketing/creatives") == "Marketing"
    assert nomes.TABELAS["marketing_insumos"] == "Insumo (Cadastros › Marketing)"
    assert nomes.TABELAS["marketing_tipos"] == "Tipo (Cadastros › Marketing)"
    assert nomes.nome_campo("tipo_id", "marketing_insumos") == "Tipo"
    assert nomes.nome_campo("obs", "marketing_insumos") == "Obs"
    assert not historico_sql.EXCLUIDAS.search("marketing_insumos")
    assert not historico_sql.EXCLUIDAS.search("marketing_tipos")


# ============================================================== M-790


def test_m790_regra_de_quem_fica():
    passa = m790.motivo_de_ficar
    assert passa("hostinguer", "fatura", "so_conta") is None
    assert passa("IP", None, "so_conta") is None, "lançada na tela, sem diferenciar maiúscula"
    assert passa(" Canva ", "", "so_conta") is None
    assert passa("company hero", "fatura", "so_conta") == m790.MOTIVO_COMPANY_HERO
    assert passa("Company Hero", None, "so_conta") == m790.MOTIVO_COMPANY_HERO
    assert passa("tuta", "reembolso", "so_conta") == m790.MOTIVO_REEMBOLSO
    assert passa("novo fornecedor", "fatura", "so_conta") == m790.MOTIVO_FORA_DA_LISTA
    assert passa(None, "fatura", "so_conta") == m790.MOTIVO_SEM_FORNECEDOR
    assert passa("mega", "fatura", "parcelamento") == m790.MOTIVO_PARCELA
    assert "origem" in passa("mega", "conta_a_receber", "so_conta")
    assert m790.acao(18) == "Contas › Pagar → Insumos: 18 contas"
    assert m790.acao(1) == "Contas › Pagar → Insumos: 1 conta"
    # O mapa do dono: 9 fornecedores, 3 tipos.
    assert Counter(m790.TIPO_DO_FORNECEDOR.values()) == {"Domínio": 1, "IA": 3, "Servidor": 5}


async def _pagar_de_teste(db: AsyncSession) -> dict:
    """Uma Pagar de teste com um de cada caso."""
    await db.execute(delete(Reembolso))
    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(FinanceiroAgente))
    await db.commit()
    tipos = await _tres_tipos(db)
    ag = {}
    for nome in ("hostinguer", "IP", "canva", "company hero", "tuta", "novo", "mega"):
        a = FinanceiroAgente(papel="fornecedor", nome=nome)
        db.add(a)
        await db.flush()
        ag[nome] = a.id
    contas = {}
    for chave, nome, venc, valor, obs, origem, extra in (
        ("h1", "hostinguer", date(2026, 12, 18), None, "a.com\nb.com", "fatura", {}),
        ("h2", "hostinguer", date(2028, 1, 2), Decimal("674.97"), None, "fatura", {}),
        ("ip", "IP", date(2026, 9, 25), Decimal("-14.10"), "proxy", None, {}),
        ("canva", "canva", date(2027, 6, 22), Decimal("0"), None, "fatura", {}),
        ("hero", "company hero", date(2027, 4, 28), Decimal("1500"), "endereço", "fatura", {}),
        ("reemb", "tuta", date(2027, 1, 1), Decimal("10"), None, "reembolso", {}),
        ("novo", "novo", date(2027, 2, 2), Decimal("1"), None, None, {}),
        (
            "parc",
            "mega",
            date(2027, 3, 3),
            Decimal("5"),
            None,
            None,
            {"parcela_tipo": "parcelamento", "parcela_numero": 1, "parcela_total": 2},
        ),
    ):
        c = FinanceiroConta(
            tipo="pagar",
            agente_id=ag[nome],
            vencimento=venc,
            valor=valor,
            observacao=obs,
            origem=origem,
            **extra,
        )
        db.add(c)
        await db.flush()
        contas[chave] = c.id
    db.add(FinanceiroConta(tipo="receber", agente_id=None, vencimento=date(2027, 1, 1)))
    await db.commit()
    return {"tipos": tipos, "contas": contas, "agentes": ag}


async def test_m790_plano(db):
    b = await _pagar_de_teste(db)
    plano = await m790.planejar(db)
    c = b["contas"]
    assert plano.insumos_antes == 0 and plano.tipos_faltando == []
    assert {x.conta_id: (x.fornecedor, x.tipo) for x in plano.passam} == {
        c["h1"]: ("hostinguer", "Domínio"),
        c["h2"]: ("hostinguer", "Domínio"),
        c["ip"]: ("IP", "Servidor"),
        c["canva"]: ("canva", "IA"),
    }
    assert {x.conta_id: x.motivo for x in plano.ficam} == {
        c["hero"]: m790.MOTIVO_COMPANY_HERO,
        c["reemb"]: m790.MOTIVO_REEMBOLSO,
        c["novo"]: m790.MOTIVO_FORA_DA_LISTA,
        c["parc"]: m790.MOTIVO_PARCELA,
    }
    assert len(plano.linhas) == 8, "só a Pagar"
    # Sem o Tipo no cadastro: não passa (e a simulação mostra o que falta).
    await db.execute(delete(MarketingTipo).where(MarketingTipo.nome == "IA"))
    await db.commit()
    plano = await m790.planejar(db)
    assert plano.tipos_faltando == ["IA"]
    assert c["canva"] not in {x.conta_id for x in plano.passam}


async def test_m790_roteiro_simula_e_grava(db, capsys):
    from scripts import insumos_da_pagar as script

    b = await _pagar_de_teste(db)
    c = b["contas"]
    await db.execute(delete(HistoricoEvento))
    await db.commit()

    def foto_pagar():
        return db.execute(
            text(
                "SELECT id, agente_id, vencimento, valor, observacao FROM financeiro_contas "
                "WHERE tipo = 'pagar' ORDER BY id"
            )
        )

    antes = (await foto_pagar()).all()

    # Simular: mostra o antes/depois e NÃO grava; não bate com o esperado de produção.
    assert await script._rodar(gravar=False) == 3
    saida = capsys.readouterr().out
    assert "ANTES:  Pagar 8 conta(s) · Insumos 0" in saida
    assert "DEPOIS: Pagar 4 conta(s) · Insumos 4" in saida
    assert "NÃO BATE com o RESULTADO ESPERADO" in saida and "SIMULAÇÃO: nada foi gravado" in saida
    assert "  hostinguer   · 18/12/2026 ·          — → Domínio" in saida
    assert "  IP           · 25/09/2026 ·     -14,10 → Servidor" in saida
    assert "company hero (fica no Financeiro)" in saida
    assert (await foto_pagar()).all() == antes

    # --gravar com o esperado de PRODUÇÃO: não bate → PARADO, nada gravado.
    assert await script._rodar(gravar=True) == 3
    assert "PARADO: não gravo nada" in capsys.readouterr().out
    assert (await foto_pagar()).all() == antes
    assert (await db.execute(select(func.count()).select_from(MarketingInsumo))).scalar_one() == 0
    assert (await db.execute(select(func.count()).select_from(HistoricoEvento))).scalar_one() == 0

    # --gravar com o esperado DESTE teste: grava.
    esperado = {
        "total": 8,
        "passam": Counter(
            {("hostinguer", "Domínio"): 2, ("ip", "Servidor"): 1, ("canva", "IA"): 1}
        ),
        "ficam": Counter({("company hero", date(2027, 4, 28)): 1}),
    }
    # Ainda não bate: ficam também a de reembolso, a de fora da lista e a parcelada.
    assert await script._rodar(gravar=True, **esperado) == 3
    capsys.readouterr()
    await db.execute(
        delete(FinanceiroConta).where(FinanceiroConta.id.in_([c["reemb"], c["novo"], c["parc"]]))
    )
    await db.commit()
    esperado["total"] = 5
    assert await script._rodar(gravar=True, **esperado) == 0
    saida = capsys.readouterr().out
    assert "BATE EXATAMENTE" in saida
    assert (
        "GRAVADO: Contas › Pagar → Insumos: 4 contas. Agora: Pagar 1 conta(s) · Insumos 4." in saida
    )

    db.expire_all()
    insumos = {i.id: i for i in (await db.scalars(select(MarketingInsumo))).all()}
    assert set(insumos) == {c["h1"], c["h2"], c["ip"], c["canva"]}, "o MESMO id da conta"
    h1 = insumos[c["h1"]]
    assert (h1.nome, h1.vencimento, h1.valor, h1.obs, h1.tipo_id) == (
        "hostinguer",
        date(2026, 12, 18),
        None,
        "a.com\nb.com",
        b["tipos"]["Domínio"],
    )
    ip = insumos[c["ip"]]
    assert (ip.nome, ip.valor, ip.obs, ip.tipo_id) == (
        "IP",
        Decimal("-14.10"),
        "proxy",
        b["tipos"]["Servidor"],
    )
    assert insumos[c["canva"]].valor == Decimal("0.00")
    pagar = (
        await db.scalars(select(FinanceiroConta.id).where(FinanceiroConta.tipo == "pagar"))
    ).all()
    assert pagar == [c["hero"]], "só a company hero fica"
    # Os fornecedores continuam no cadastro Financeiro; a Receber não muda.
    assert (await db.execute(select(func.count()).select_from(FinanceiroAgente))).scalar_one() == 7
    assert (
        await db.execute(
            select(func.count())
            .select_from(FinanceiroConta)
            .where(FinanceiroConta.tipo == "receber")
        )
    ).scalar_one() == 1

    # O Histórico: um evento do Sistema, na tela Insumos, com o insumo criado e a conta apagada.
    (ev,) = (await db.scalars(select(HistoricoEvento))).all()
    assert (ev.ator_nome, ev.ator_id, ev.via, ev.tela, ev.acao) == (
        "Sistema",
        None,
        "sistema",
        "Cadastros › Marketing › Insumos",
        "Contas › Pagar → Insumos: 4 contas",
    )
    assert ev.n_alteracoes == 8
    alteracoes = (
        await db.execute(
            select(HistoricoAlteracao.tabela, HistoricoAlteracao.operacao, func.count())
            .where(HistoricoAlteracao.req_id == ev.req_id)
            .group_by(HistoricoAlteracao.tabela, HistoricoAlteracao.operacao)
        )
    ).all()
    assert sorted(tuple(x) for x in alteracoes) == [
        ("financeiro_contas", "D", 4),
        ("marketing_insumos", "I", 4),
    ]

    # Rodar de novo: nada mais passa (as 4 já saíram da Pagar).
    assert await script._rodar(gravar=False) == 3
    assert "PASSAM (0)" in capsys.readouterr().out
    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(FinanceiroAgente))
    await db.execute(delete(HistoricoEvento))
    await db.commit()


async def test_m790_travas_a_mais_e_insumo_ja_cadastrado(db):
    """As travas que não estão no texto (para não perder dado): cada uma deixa a conta na Pagar
    com o motivo, e a simulação deixa de bater (com --gravar, nada grava). Insumo já cadastrado
    (lançado à mão antes da passagem) também faz não bater: viraria repetido."""
    from scripts import insumos_da_pagar as script

    b = await _pagar_de_teste(db)
    c = b["contas"]
    esperado = {
        "total": 5,
        "passam": Counter(
            {("hostinguer", "Domínio"): 2, ("ip", "Servidor"): 1, ("canva", "IA"): 1}
        ),
        "ficam": Counter({("company hero", date(2027, 4, 28)): 1}),
    }
    await db.execute(
        delete(FinanceiroConta).where(FinanceiroConta.id.in_([c["reemb"], c["novo"], c["parc"]]))
    )
    await db.commit()
    assert script.diferencas(await m790.planejar(db), **esperado) == [], "a base bate"

    # Um insumo lançado à mão (outro id): bate em tudo, menos nos Insumos de antes.
    db.add(MarketingInsumo(tipo_id=b["tipos"]["Domínio"], nome="hostinguer"))
    await db.commit()
    dif = script.diferencas(await m790.planejar(db), **esperado)
    assert dif == [
        "já há 1 insumo(s) no cadastro (esperado 0: a passagem tem de ser a primeira coisa nele,"
        " senão pode repetir insumo)"
    ]
    assert await script._rodar(gravar=True, **esperado) == 3, "PARADO: nada grava"
    assert (await db.execute(select(func.count()).select_from(MarketingInsumo))).scalar_one() == 1
    await db.execute(delete(MarketingInsumo))
    await db.commit()

    # O id de uma conta já é de um insumo; um reembolso aponta para outra; Obs longa; Emissão.
    db.add(MarketingInsumo(id=c["h2"], tipo_id=b["tipos"]["Domínio"], nome="hostinguer"))
    db.add(Reembolso(conta_id=c["ip"]))
    await db.execute(
        text("UPDATE financeiro_contas SET observacao = :o WHERE id = :i"),
        {"o": "x" * 2001, "i": c["canva"]},
    )
    await db.execute(
        text("UPDATE financeiro_contas SET emissao = '2026-12-01' WHERE id = :i"), {"i": c["h1"]}
    )
    await db.commit()
    db.expire_all()
    plano = await m790.planejar(db)
    assert {x.conta_id: x.motivo for x in plano.ficam} == {
        c["hero"]: m790.MOTIVO_COMPANY_HERO,
        c["h2"]: m790.MOTIVO_JA_E_INSUMO,
        c["ip"]: m790.MOTIVO_REEMBOLSO_APONTA,
        c["canva"]: m790.MOTIVO_OBS_LONGA,
    }
    (h1,) = plano.passam
    assert h1.conta_id == c["h1"] and h1.avisos == ["a Emissão não passa (o insumo não tem)"]
    dif = script.diferencas(plano, **esperado)
    assert any(d.startswith("aviso: hostinguer 18/12/2026: a Emissão") for d in dif), dif
    assert sum(d.startswith("fica por outro motivo:") for d in dif) == 3, dif
    await db.execute(delete(Reembolso))
    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(FinanceiroAgente))
    await db.commit()


async def test_m790_conta_mudou_depois_da_simulacao_nada_grava(db):
    """O gravar trava as contas e confere que nenhuma mudou desde o plano (alguém editando a conta
    na tela): mudou → ContaMudouError antes de criar qualquer insumo; quem chama desfaz."""
    b = await _pagar_de_teste(db)
    c = b["contas"]
    # As contas presas na sessão (como no roteiro, que planeja e grava na mesma): sem o
    # populate_existing, o gravar compararia o objeto velho e não veria a mudança.
    vivas = (await db.scalars(select(FinanceiroConta))).all()
    assert vivas
    plano = await m790.planejar(db)
    await db.execute(text("UPDATE financeiro_contas SET valor = 999 WHERE id = :i"), {"i": c["h2"]})
    with pytest.raises(m790.ContaMudouError, match="mudou depois da simulação"):
        await m790.gravar(db, plano)
    await db.rollback()
    assert (await db.execute(select(func.count()).select_from(MarketingInsumo))).scalar_one() == 0
    n = (
        await db.execute(
            select(func.count()).select_from(FinanceiroConta).where(FinanceiroConta.tipo == "pagar")
        )
    ).scalar_one()
    assert n == 8
    # Um reembolso que passou a apontar depois do plano também para.
    plano = await m790.planejar(db)
    db.add(Reembolso(conta_id=c["canva"]))
    await db.flush()
    with pytest.raises(m790.ContaMudouError, match="reembolso"):
        await m790.gravar(db, plano)
    await db.rollback()
    await db.execute(delete(Reembolso))
    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(FinanceiroAgente))
    await db.commit()


async def test_m790_falha_no_meio_nao_grava_nada(db, monkeypatch):
    """Uma transação só: se algo falha depois de criar os insumos e apagar as contas (aqui, o
    registro do Histórico), tudo volta — nenhum insumo, nenhuma conta a menos, nenhum evento."""
    from app.historico import sistema as historico_sistema
    from scripts import insumos_da_pagar as script

    b = await _pagar_de_teste(db)
    c = b["contas"]
    await db.execute(
        delete(FinanceiroConta).where(FinanceiroConta.id.in_([c["reemb"], c["novo"], c["parc"]]))
    )
    await db.execute(delete(HistoricoEvento))
    await db.commit()

    async def quebra(*_a, **_k):
        raise RuntimeError("falha de teste no meio da gravação")

    monkeypatch.setattr(historico_sistema, "registrar", quebra)
    with pytest.raises(RuntimeError, match="falha de teste"):
        await script._rodar(
            gravar=True,
            total=5,
            passam=Counter(
                {("hostinguer", "Domínio"): 2, ("ip", "Servidor"): 1, ("canva", "IA"): 1}
            ),
            ficam=Counter({("company hero", date(2027, 4, 28)): 1}),
        )
    db.expire_all()
    assert (await db.execute(select(func.count()).select_from(MarketingInsumo))).scalar_one() == 0
    pagar = (
        await db.execute(
            select(func.count()).select_from(FinanceiroConta).where(FinanceiroConta.tipo == "pagar")
        )
    ).scalar_one()
    assert pagar == 5
    assert (await db.execute(select(func.count()).select_from(HistoricoEvento))).scalar_one() == 0
    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(FinanceiroAgente))
    await db.commit()


async def test_m790_roteiro_conta_mudou_vira_parado(db, monkeypatch, capsys):
    """Conta que muda entre a simulação e a gravação: o roteiro diz PARADO e devolve 3 (nada grava),
    em vez de sair com o erro cru."""
    from scripts import insumos_da_pagar as script

    b = await _pagar_de_teste(db)
    c = b["contas"]
    await db.execute(
        delete(FinanceiroConta).where(FinanceiroConta.id.in_([c["reemb"], c["novo"], c["parc"]]))
    )
    await db.commit()

    async def mudou(*_a, **_k):
        raise m790.ContaMudouError("a conta X (hostinguer) mudou depois da simulação; rode de novo")

    monkeypatch.setattr(m790, "gravar", mudou)
    r = await script._rodar(
        gravar=True,
        total=5,
        passam=Counter({("hostinguer", "Domínio"): 2, ("ip", "Servidor"): 1, ("canva", "IA"): 1}),
        ficam=Counter({("company hero", date(2027, 4, 28)): 1}),
    )
    assert r == 3
    assert "PARADO: não gravo nada (a conta X (hostinguer) mudou" in capsys.readouterr().out
    assert (await db.execute(select(func.count()).select_from(MarketingInsumo))).scalar_one() == 0
    await db.execute(delete(FinanceiroConta))
    await db.execute(delete(FinanceiroAgente))
    await db.commit()
