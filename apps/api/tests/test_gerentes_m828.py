"""M-828 e M-830 (Prévia 151, 13/12/2026): a Melhoria da equipe e o excluir em massa no Resumo
de todos os Gerentes; a área 'chamados' (o Gerente da Pós-venda › Chamados).

Pedido do dono (13/12/2026):
- A coluna Melhoria do Resumo fica em branco, digitada pela equipe para orientar o gerente, num
  campo NOVO (`melhoria_equipe`). O `melhoria` de hoje (o texto que o robô escreveu) fica como
  está: a rota nova nunca mexe nele e nenhuma linha é regravada.
- O Resumo exclui as linhas MARCADAS (só os ids, até 1.000), cada uma conferida de novo; nunca a
  tarefa, nem nada fora do Resumo. Só o administrador (M-823).
- M-830: a área 'chamados' (só do administrador, com centro, como a Pedidos).

Aqui: a 0638 (uma ponta só; as colunas novas vazias; o CHECK aceita a Chamados; desce e sobe); a
regra e o link da Chamados; o PATCH melhoria-equipe; o POST resumo/excluir-varios.
"""

# ruff: noqa: S608, F811
from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Alert, AlertType, Base, PricingTarefa, PricingTarefaResumo, UserRole
from app.models.pricing_tarefa import AREA_CHAMADOS, AREAS, AREAS_SEM_CENTRO
from app.services import gerentes
from app.services import precos_tarefas as svc
from app.services import precos_tarefas_disparo as disparo
from app.services.alerts import emit_alert
from app.services.excluir_varios import LIMITE, MOTIVO_LIMITE, MOTIVO_SEM_CONFERENCIA
from tests.test_precos_tarefas import TAREFA, _corpo, _linha, _pessoa, cenario, resumo  # noqa: F401

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0638_pricing_resumo_melhoria_equipe.py"
REVISAO = "0638_pricing_resumo_melhoria_equipe"
# A ponta do main na hora de publicar (a 0638 vai sempre por cima dela: uma ponta só).
# A ponta do main na hora de publicar (14/12, depois da M-855, da M-832 e da M-833).
DOWN = "0634_reembolsos_situacao"
ADMIN_ONLY = {"code": "admin_only"}
TUDO = {"view": True, "edit": True, "delete": True}
LINK_CHAMADOS = "/chamados?tab=gerente&gerente=resumo"
SUMIU = "Esta linha já não está no Resumo."
URL_EXCLUIR = "/api/pricing/resumo/excluir-varios"


def _carregar(caminho: Path = _MIGRATION, nome: str = "migration_0638"):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _url_melhoria(linha_id: Any) -> str:
    return f"/api/pricing/resumo/{linha_id}/melhoria-equipe"


# ------------------------------------------------------------------ a migration 0638


def test_0638_uma_ponta_so_com_as_listas_do_model():
    mod = _carregar()
    assert mod.revision == REVISAO
    assert mod.down_revision == DOWN
    assert mod.AREAS == AREAS
    assert mod.AREAS[-1] == "chamados" == AREA_CHAMADOS
    # A Chamados tem centro (como a Pedidos): a lista sem centro não muda.
    assert "chamados" not in AREAS_SEM_CENTRO
    # O texto dos CHECKs de área é o do model (o que o SQLAlchemy grava no banco de teste).
    no_model = {
        ck.name: str(ck.sqltext)
        for ck in PricingTarefa.__table__.constraints
        if getattr(ck, "name", None) == "ck_pricing_tarefas_area"
    }
    no_resumo = {
        ck.name: str(ck.sqltext)
        for ck in PricingTarefaResumo.__table__.constraints
        if getattr(ck, "name", None) == "ck_pricing_tarefas_resumo_area"
    }
    checks = {nome: expr for _t, nome, expr in mod.CHECKS}
    assert checks["ck_pricing_tarefas_area"] == no_model["ck_pricing_tarefas_area"]
    assert checks["ck_pricing_tarefas_resumo_area"] == no_resumo["ck_pricing_tarefas_resumo_area"]
    # Os de antes são os da 0632 (a última que mexeu neles).
    m0632 = _carregar(
        _RAIZ / "alembic" / "versions" / "0632_pricing_tarefas_juridico.py", "migration_0632"
    )
    da_0632 = {n: e for _t, n, e in m0632.CHECKS}
    assert {n: e for _t, n, e in mod.CHECKS_ANTES} == {
        n: da_0632[n] for n in ("ck_pricing_tarefas_area", "ck_pricing_tarefas_resumo_area")
    }
    # As 4 colunas novas são as do model (vazias).
    colunas = PricingTarefaResumo.__table__.columns
    for nome in mod.COLUNAS:
        assert colunas[nome].nullable, nome
    nomes_fk = {fk.constraint.name for fk in PricingTarefaResumo.__table__.foreign_keys}
    assert mod.FK in nomes_fk, nomes_fk
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    pontas = roteiro.get_heads()
    assert len(pontas) == 1, pontas
    corrente = {r.revision for r in roteiro.walk_revisions("base", pontas[0])}
    assert {REVISAO, DOWN} <= corrente


@pytest.mark.asyncio
async def test_0638_colunas_vazias_aceita_a_chamados_desce_e_sobe(db: AsyncSession, capsys):
    mod = _carregar()
    rascunho = f"{Base.metadata.schema}_m0638"
    tarefas = f'"{rascunho}".pricing_tarefas'
    resumo_ = f'"{rascunho}".pricing_tarefas_resumo'
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # Só o que a 0638 toca, com os CHECKs de antes (os da 0632).
    antes = "(" + ", ".join(f"'{a}'" for a in mod.AREAS_ANTES) + ")"
    await db.execute(text(f'CREATE TABLE "{rascunho}".users (id uuid PRIMARY KEY)'))
    await db.execute(
        text(
            f"CREATE TABLE {tarefas} (id uuid PRIMARY KEY, "
            "area text NOT NULL DEFAULT 'vendas', "
            f"CONSTRAINT ck_pricing_tarefas_area CHECK (area IN {antes}))"
        )
    )
    await db.execute(
        text(
            f"CREATE TABLE {resumo_} (id uuid PRIMARY KEY, melhoria text, "
            "area text NOT NULL DEFAULT 'vendas', "
            f"CONSTRAINT ck_pricing_tarefas_resumo_area CHECK (area IN {antes}))"
        )
    )
    pessoa = uuid.uuid4()
    await db.execute(text(f'INSERT INTO "{rascunho}".users (id) VALUES (:i)'), {"i": pessoa})
    velha = uuid.uuid4()
    await db.execute(
        text(f"INSERT INTO {resumo_} (id, melhoria) VALUES (:i, 'texto do robô')"), {"i": velha}
    )
    await db.execute(text(f"INSERT INTO {tarefas} (id) VALUES (:i)"), {"i": uuid.uuid4()})
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    async def _passo(passo: str) -> None:
        conn = await db.connection()
        await conn.run_sync(_rodar, passo)
        await db.commit()

    async def _gravar(tabela: str, **kw: Any) -> None:
        campos = {"id": uuid.uuid4(), **kw}
        nomes_ = ", ".join(campos)
        valores = ", ".join(f":{k}" for k in campos)
        await db.execute(text(f"INSERT INTO {tabela} ({nomes_}) VALUES ({valores})"), campos)
        await db.commit()

    async def _recusa(tabela: str, **kw: Any) -> None:
        with pytest.raises(IntegrityError):
            await _gravar(tabela, **kw)
        await db.rollback()

    async def _colunas() -> set[str]:
        r = await db.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = 'pricing_tarefas_resumo'"
            ),
            {"s": rascunho},
        )
        return set(r.scalars().all())

    await _recusa(tarefas, area="chamados")
    await _recusa(resumo_, area="chamados")
    mod.SCHEMA = rascunho
    try:
        await _passo("upgrade")
        assert set(mod.COLUNAS) <= await _colunas()
        # A linha de antes fica como estava: o texto do robô no `melhoria`, a nova vazia.
        linha = (
            await db.execute(
                text(f"SELECT melhoria, melhoria_equipe, melhoria_equipe_por FROM {resumo_}")
            )
        ).one()
        assert tuple(linha) == ("texto do robô", None, None)
        validados = (
            await db.execute(
                text(
                    "SELECT co.conname, co.convalidated FROM pg_constraint co "
                    "JOIN pg_namespace n ON n.oid = co.connamespace "
                    "WHERE n.nspname = :s AND co.contype IN ('c', 'f')"
                ),
                {"s": rascunho},
            )
        ).all()
        assert dict(validados) == {
            "ck_pricing_tarefas_area": True,
            "ck_pricing_tarefas_resumo_area": True,
            mod.FK: True,
        }
        await _gravar(tarefas, area="chamados")
        await _gravar(resumo_, area="chamados", melhoria_equipe="olhar o prazo")
        await _gravar(resumo_, area="vendas", melhoria_equipe_por=pessoa)
        await _recusa(resumo_, area="vendas", melhoria_equipe_por=uuid.uuid4())  # a FK
        await _recusa(tarefas, area="xyz")
        # A pessoa sai: a linha fica, sem o "por" (SET NULL).
        await db.execute(text(f'DELETE FROM "{rascunho}".users'))
        await db.commit()
        assert (
            await db.execute(text(f"SELECT count(*) FROM {resumo_} WHERE area = 'vendas'"))
        ).scalar_one() == 2

        await _passo("downgrade")
        saida = capsys.readouterr().out
        assert "[0638] saíram 1 tarefa(s) e 1 linha(s) do Resumo da Chamados;" in saida
        assert "1 linha(s) perderam a Melhoria da equipe" in saida
        assert not set(mod.COLUNAS) & await _colunas()
        await _recusa(tarefas, area="chamados")
        assert (
            await db.execute(text(f"SELECT melhoria FROM {resumo_} WHERE id = :i"), {"i": velha})
        ).scalar_one() == "texto do robô"

        await _passo("upgrade")
        await _gravar(tarefas, area="chamados")
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


@pytest.mark.asyncio
async def test_o_banco_aceita_a_chamados_com_centro(db: AsyncSession, cenario):
    c = cenario
    celular_id = c["celular"].id
    t = PricingTarefa(
        area="chamados", tarefa="x", vezes_por_dia=1, cobranca_tipo="nenhuma", segment_id=None
    )
    db.add(t)
    # Sem centro, a Chamados é recusada (o CHECK do centro não muda).
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
    db.add(
        PricingTarefa(
            area="chamados",
            tarefa="x",
            vezes_por_dia=1,
            cobranca_tipo="nenhuma",
            segment_id=celular_id,
        )
    )
    await db.commit()


# ------------------------------------------------------------------ a regra da Chamados


def test_a_regra_e_o_link_da_chamados():
    assert "chamados" in gerentes.AREAS_COM_TELA
    assert gerentes.validar_area("chamados") == "chamados"
    regra = gerentes.REGRAS["chamados"]
    assert (regra.nome, regra.so_administrador, regra.aviso_so_quem_ve) == (
        "Chamados",
        True,
        False,
    )
    assert gerentes.link_do_resumo("chamados") == LINK_CHAMADOS
    assert disparo.link_do_resumo(None, "chamados") == LINK_CHAMADOS
    assert gerentes.no_aviso("chamados") == "Chamados › Gerente · "
    admin = _pessoa("admin", role=UserRole.ADMIN)
    atendente = _pessoa("atendente", permissions={"chamados": TUDO, "tabela_precos": TUDO})
    for oque in ("tarefas", "resumo"):
        assert gerentes.pode_ver(admin, "chamados", oque)
        assert not gerentes.pode_ver(atendente, "chamados", oque)
        with pytest.raises(HTTPException) as e:
            gerentes.exigir(atendente, "chamados", oque)
        assert (e.value.status_code, e.value.detail) == (403, ADMIN_ONLY)
    assert "chamados" in gerentes.areas_do_resumo(admin)
    assert "chamados" not in gerentes.areas_do_resumo(atendente)


@pytest.mark.asyncio
async def test_a_lista_da_chamados_e_propria_e_comeca_vazia(client: AsyncClient, auth_as, cenario):
    """M-830: a Chamados tem a lista dela (começa vazia), com centro, plataformas e contas como a
    Pedidos; só o administrador (o atendente com a Chamados leva 403)."""
    c = cenario
    auth_as(c["admin"])
    r = await client.get("/api/pricing/tarefas", params={"area": "chamados"})
    assert (r.status_code, r.json()) == (200, [])
    r = await client.get("/api/pricing/resumo", params={"area": "chamados", "dept": "celular"})
    assert (r.status_code, r.json()["linhas"]) == (200, [])
    r = await client.post(
        "/api/pricing/tarefas", json=_corpo(c, area="chamados", tarefa="Responder os chamados")
    )
    assert r.status_code == 201, r.text
    assert r.json()["area"] == "chamados"
    r = await client.get("/api/pricing/tarefas", params={"area": "chamados"})
    assert [t["tarefa"] for t in r.json()] == ["Responder os chamados"]
    # A Vendas e a Pedidos não veem a tarefa da Chamados.
    for area in ("vendas", "pedidos"):
        r = await client.get("/api/pricing/tarefas", params={"area": area})
        assert "Responder os chamados" not in [t["tarefa"] for t in r.json()]
    r = await client.get(
        "/api/pricing/tarefas/opcoes", params={"area": "chamados", "dept": "celular"}
    )
    assert r.status_code == 200
    atendente = _pessoa("atendente", permissions={"chamados": TUDO})
    auth_as(atendente)
    r = await client.get("/api/pricing/tarefas", params={"area": "chamados"})
    assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY)


# ------------------------------------------------------------------ a Melhoria da equipe


async def _alerta(db: AsyncSession, linha: PricingTarefaResumo) -> None:
    await emit_alert(
        db,
        type=AlertType.TABELA_PRECOS_MELHORIA,
        title="Escreva a melhoria",
        escopo="adm",
        dedupe_key=svc.chave_aviso_melhoria(linha.id),
    )
    await db.commit()


async def _chaves(db: AsyncSession) -> list[str]:
    return sorted((await db.execute(select(Alert.dedupe_key))).scalars().all())


@pytest.mark.asyncio
async def test_melhoria_da_equipe_grava_so_o_campo_novo(
    client: AsyncClient, auth_as, cenario, resumo, db: AsyncSession
):
    c = cenario
    vortan, mega = resumo["vortan"], resumo["mega"]
    # A linha com o texto antigo do robô no `melhoria` (o que o agente escrevia até 13/12).
    vortan.melhoria = "Texto do robô"
    vortan.melhoria_por_nome = "Agente vortan · Amazon"
    await db.commit()
    await _alerta(db, vortan)
    await _alerta(db, resumo["atlas"])

    auth_as(c["admin"])
    r = await client.patch(_url_melhoria(vortan.id), json={"melhoria_equipe": "  Olhar o frete  "})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["melhoria_equipe"] == "Olhar o frete"
    assert corpo["melhoria_equipe_por_nome"] == "heisenberg"
    assert corpo["melhoria_equipe_em"] is not None
    # O campo antigo não muda.
    assert (corpo["melhoria"], corpo["melhoria_por_nome"]) == (
        "Texto do robô",
        "Agente vortan · Amazon",
    )
    # O aviso "Escreva a melhoria" da linha sai; o da outra fica.
    assert await _chaves(db) == [svc.chave_aviso_melhoria(resumo["atlas"].id)]

    # Vale também na linha SEM erro (a orientação é livre).
    r = await client.patch(_url_melhoria(mega.id), json={"melhoria_equipe": "Conferir"})
    assert (r.status_code, r.json()["melhoria_equipe"]) == (200, "Conferir")

    # A lista traz o campo novo.
    r = await client.get("/api/pricing/resumo", params={"segment_id": str(c["celular"].id)})
    por_conta = {x["conta"]: x for x in r.json()["linhas"]}
    assert por_conta["vortan"]["melhoria_equipe"] == "Olhar o frete"
    assert por_conta["atlas"]["melhoria_equipe"] is None

    # Vazia (ou só espaços) limpa tudo; o `melhoria` antigo continua.
    r = await client.patch(_url_melhoria(vortan.id), json={"melhoria_equipe": "   "})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["melhoria_equipe"], corpo["melhoria_equipe_por_nome"]) == (None, None)
    assert corpo["melhoria_equipe_em"] is None and corpo["melhoria"] == "Texto do robô"
    r = await client.patch(_url_melhoria(vortan.id), json={})
    assert r.status_code == 200 and r.json()["melhoria_equipe"] is None

    # Grande demais: 422, nada muda.
    r = await client.patch(_url_melhoria(mega.id), json={"melhoria_equipe": "x" * 2001})
    assert r.status_code == 422
    # A linha que não existe: 404 resumo_not_found.
    r = await client.patch(_url_melhoria(uuid.uuid4()), json={"melhoria_equipe": "x"})
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "resumo_not_found")

    vortan_id, mega_id, admin_id = vortan.id, mega.id, c["admin"].id
    db.expire_all()
    guardada = await db.get(PricingTarefaResumo, vortan_id)
    assert (guardada.melhoria, guardada.melhoria_equipe) == ("Texto do robô", None)
    guardada = await db.get(PricingTarefaResumo, mega_id)
    assert (guardada.melhoria_equipe, guardada.melhoria_equipe_por) == ("Conferir", admin_id)
    assert guardada.melhoria is None


@pytest.mark.asyncio
async def test_melhoria_da_equipe_so_do_administrador(
    client: AsyncClient, auth_as, cenario, resumo, db: AsyncSession
):
    c = cenario
    vortan = resumo["vortan"]
    await _alerta(db, vortan)
    antes = await _chaves(db)
    # O londres é da equipe da linha e tem o ver das Tarefas: M-823, só o administrador.
    for quem in (c["londres"], c["so_tabela"]):
        auth_as(quem)
        r = await client.patch(_url_melhoria(vortan.id), json={"melhoria_equipe": "x"})
        assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY)
        r = await client.patch(_url_melhoria(vortan.id), json={"melhoria_equipe": 5})
        assert r.status_code == 403, "o 403 vem antes do corpo"
    assert await _chaves(db) == antes
    vortan_id = vortan.id
    db.expire_all()
    assert (await db.get(PricingTarefaResumo, vortan_id)).melhoria_equipe is None


@pytest.mark.asyncio
async def test_melhoria_da_equipe_na_linha_de_outra_area(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    """A linha da Chamados (M-830) e a do Jurídico: o administrador escreve em todas."""
    c = cenario
    agora = datetime.now(UTC)
    linhas = [
        _linha(c, "vortan", [1], agora, area="chamados", erro=True),
        _linha(c, "x", [], agora, area="juridico", segment_id=None, plataforma=""),
    ]
    db.add_all(linhas)
    await db.commit()
    auth_as(c["admin"])
    for linha in linhas:
        r = await client.patch(_url_melhoria(linha.id), json={"melhoria_equipe": "ok"})
        assert (r.status_code, r.json()["area"]) == (200, linha.area)


# ------------------------------------------------------------------ excluir as marcadas


async def _ids_no_banco(db: AsyncSession) -> set[str]:
    stmt = select(PricingTarefaResumo.id).execution_options(populate_existing=True)
    return {str(i) for i in (await db.execute(stmt)).scalars().all()}


async def _tarefas_no_banco(db: AsyncSession) -> int:
    stmt = select(PricingTarefa.id).execution_options(populate_existing=True)
    return len((await db.execute(stmt)).scalars().all())


@pytest.mark.asyncio
async def test_exclui_so_as_linhas_marcadas(
    client: AsyncClient, auth_as, cenario, resumo, db: AsyncSession
):
    c = cenario
    vortan, atlas = resumo["vortan"], resumo["atlas"]
    await _alerta(db, vortan)
    await _alerta(db, atlas)
    todas = await _ids_no_banco(db)
    tarefas = await _tarefas_no_banco(db)
    a, b = str(vortan.id), str(resumo["mega"].id)

    auth_as(c["admin"])
    r = await client.post(URL_EXCLUIR, json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [a, b], "recusados": [], "notas": []}
    assert await _ids_no_banco(db) == todas - {a, b}, "só as marcadas saem"
    assert await _tarefas_no_banco(db) == tarefas, "nenhuma tarefa sai"
    # O aviso da linha excluída sai do sino; o da outra fica.
    assert await _chaves(db) == [svc.chave_aviso_melhoria(atlas.id)]

    # A que já saiu e a que não é id voltam recusadas, com a frase; as outras seguem.
    c_ = str(resumo["sem"].id)
    r = await client.post(URL_EXCLUIR, json={"ids": [a, "nao-e-id", c_, c_]})
    corpo = r.json()
    assert corpo["excluidos"] == [c_], "a repetida conta uma vez"
    assert corpo["recusados"] == [
        {"id": a, "nome": a, "motivo": SUMIU},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": SUMIU},
    ]
    # Lista vazia: nada sai.
    r = await client.post(URL_EXCLUIR, json={"ids": []})
    assert r.status_code in (200, 422)
    assert await _ids_no_banco(db) == todas - {a, b, c_}


@pytest.mark.asyncio
async def test_excluir_so_do_administrador_e_na_cerca(
    client: AsyncClient, auth_as, cenario, resumo, db: AsyncSession
):
    c = cenario
    todas = await _ids_no_banco(db)
    ids = sorted(todas)
    for quem in (c["londres"], c["so_tabela"]):
        auth_as(quem)
        r = await client.post(URL_EXCLUIR, json={"ids": ids})
        assert (r.status_code, r.json()["detail"]) == (403, ADMIN_ONLY)
    assert await _ids_no_banco(db) == todas
    # O "só conferir" não existe aqui: recusa sem ler nem apagar.
    auth_as(c["admin"])
    r = await client.post(URL_EXCLUIR, json={"ids": ids[:1], "so_conferir": True})
    assert (r.status_code, r.json()["detail"]) == (400, MOTIVO_SEM_CONFERENCIA)
    assert await _ids_no_banco(db) == todas


@pytest.mark.asyncio
async def test_excluir_mil_e_uma_recusa_todas(
    client: AsyncClient, auth_as, cenario, resumo, db: AsyncSession
):
    c = cenario
    auth_as(c["admin"])
    todas = await _ids_no_banco(db)
    a = str(resumo["vortan"].id)
    ids = [a, *(str(uuid.uuid4()) for _ in range(LIMITE))]
    r = await client.post(URL_EXCLUIR, json={"ids": ids})
    corpo = r.json()
    assert corpo["excluidos"] == []
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _ids_no_banco(db) == todas
    r = await client.post(URL_EXCLUIR, json={"ids": ids[:LIMITE]})
    assert r.json()["excluidos"] == [a]
    assert await _ids_no_banco(db) == todas - {a}


@pytest.mark.asyncio
async def test_excluir_recusada_mostra_o_nome_da_linha(
    client: AsyncClient, auth_as, cenario, resumo, db: AsyncSession, monkeypatch
):
    """Uma linha que quebra no meio volta inteira, com o nome "tarefa · Plataforma · conta"."""
    from app.routers import pricing_tarefas as rota

    c = cenario
    auth_as(c["admin"])
    a, b = str(resumo["vortan"].id), str(resumo["atlas"].id)
    original = svc.tirar_aviso_da_melhoria

    async def quebra_na_b(session, linha_id):
        await original(session, linha_id)
        if str(linha_id) == b:
            raise RuntimeError("quebrou no meio")

    monkeypatch.setattr(rota.svc, "tirar_aviso_da_melhoria", quebra_na_b)
    r = await client.post(URL_EXCLUIR, json={"ids": [a, b]})
    corpo = r.json()
    assert corpo["excluidos"] == [a]
    assert len(corpo["recusados"]) == 1
    assert corpo["recusados"][0]["id"] == b
    assert corpo["recusados"][0]["nome"] == f"{TAREFA} · Amazon · atlas"
    assert b in await _ids_no_banco(db)
