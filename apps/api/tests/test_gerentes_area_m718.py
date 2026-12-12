"""M-718 (10/12/2026, Prévia 132): a área das tarefas e do Resumo — o Gerente do Estoque.

"Lista PRÓPRIA do Estoque: a tarefa criada no Estoque › Gerente só aparece no Estoque, e as da
Vendas só na Vendas (as 9 atuais continuam da Vendas). Guardar na tarefa a tela/área (…, padrão
'vendas' para as existentes) e filtrar lista, resumo, Excel e contagem por área. Disparo, cobrança
e sino continuam funcionando igual para as duas." Quem vê (decisão do Eduardo, 10/12/2026): "quem já
vê a tela" — o Gerente do Estoque é de quem abre o Estoque; incluir, editar e excluir, só o
administrador.

Aqui: a 0608 (uma ponta só; as tarefas e o Resumo de antes ficam 'vendas'; o CHECK; desce e sobe),
as rotas com `?area=` (a Vendas sem o parâmetro fica igual; a lista, o Resumo e a melhoria de cada
área não se misturam; área sem tela = 422; o Estoque é de quem abre o Estoque, com 403 para os
outros) e o disparo (a linha do Resumo leva a área da tarefa; o sino do Estoque leva ao Gerente do
Estoque e vai só a quem abre o Estoque, administradores incluídos).
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Alert, AlertType, Base, PricingTarefa, PricingTarefaResumo
from app.models.pricing_tarefa import AREAS
from app.services import gerentes
from app.services import precos_tarefas as svc
from app.services import precos_tarefas_disparo as disparo
from tests.test_precos_tarefas import TAREFA, VER, _corpo, _pessoa, cenario  # noqa: F401

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0608_pricing_tarefas_area.py"
REVISAO = "0608_pricing_tarefas_area"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0608", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ a migration 0608


def test_0604_numa_ponta_so_depois_da_0603_com_as_areas_do_model():
    mod = _carregar()
    assert mod.revision == REVISAO
    assert mod.down_revision == "0607_financeiro_contas"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    pontas = roteiro.get_heads()
    assert len(pontas) == 1, pontas
    assert REVISAO in {r.revision for r in roteiro.walk_revisions("base", pontas[0])}
    # A 0608 tem a lista dela (fixa); M-801 (0625): a Valuation e a Compras vêm depois.
    assert (
        mod.AREAS
        == AREAS[:7]
        == ("vendas", "estoque", "marketing", "conciliacao", "pedidos", "contas", "atendimento")
    )
    assert AREAS[7:] == ("valuation", "compras")


@pytest.mark.asyncio
async def test_0604_sobe_com_vendas_nas_de_hoje_recusa_area_estranha_desce_e_sobe(db: AsyncSession):
    mod = _carregar()
    rascunho = f"{Base.metadata.schema}_m0608"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(
        text(f'CREATE TABLE "{rascunho}".pricing_tarefas (id uuid PRIMARY KEY, tarefa text)')
    )
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".pricing_tarefas_resumo ('
            "id uuid PRIMARY KEY, tarefa_id uuid, executada_em timestamptz NOT NULL DEFAULT now())"
        )
    )
    # As 9 tarefas da Vendas (produção em 10/12/2026) e uma linha do Resumo de cada.
    ids = [uuid.uuid4() for _ in range(9)]
    for i, tid in enumerate(ids):
        await db.execute(
            text(f'INSERT INTO "{rascunho}".pricing_tarefas VALUES (:i, :t)'),
            {"i": tid, "t": f"tarefa {i}"},
        )
        await db.execute(
            text(f'INSERT INTO "{rascunho}".pricing_tarefas_resumo (id, tarefa_id) VALUES (:i, :t)'),
            {"i": uuid.uuid4(), "t": tid},
        )
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    async def _passo(passo: str) -> None:
        conn = await db.connection()
        await conn.run_sync(_rodar, passo)
        await db.commit()

    async def _areas(tabela: str) -> list[str]:
        return list(
            (await db.execute(text(f'SELECT area FROM "{rascunho}".{tabela} ORDER BY area')))
            .scalars()
            .all()
        )

    mod.SCHEMA = rascunho
    try:
        await _passo("upgrade")
        assert await _areas("pricing_tarefas") == ["vendas"] * 9
        assert await _areas("pricing_tarefas_resumo") == ["vendas"] * 9
        for tabela in ("pricing_tarefas", "pricing_tarefas_resumo"):
            with pytest.raises(IntegrityError):
                await db.execute(
                    text(f"INSERT INTO \"{rascunho}\".{tabela} (id, area) VALUES (:i, 'compras')"),
                    {"i": uuid.uuid4()},
                )
            await db.rollback()
        # Uma tarefa do Estoque e uma linha dela: o downgrade tira as duas (sem a coluna elas
        # apareceriam na Vendas); as da Vendas ficam.
        estoque = uuid.uuid4()
        await db.execute(
            text(f"INSERT INTO \"{rascunho}\".pricing_tarefas (id, tarefa, area) VALUES (:i, 'x', 'estoque')"),
            {"i": estoque},
        )
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".pricing_tarefas_resumo (id, tarefa_id, area) '
                "VALUES (:i, :t, 'estoque')"
            ),
            {"i": uuid.uuid4(), "t": estoque},
        )
        await db.commit()
        await _passo("downgrade")
        total = (await db.execute(text(f'SELECT count(*) FROM "{rascunho}".pricing_tarefas'))).scalar_one()
        assert total == 9
        colunas = (
            await db.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns "
                    "WHERE table_schema = :s AND column_name = 'area'"
                ),
                {"s": rascunho},
            )
        ).scalar_one()
        assert colunas == 0
        await _passo("upgrade")
        assert await _areas("pricing_tarefas") == ["vendas"] * 9
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ------------------------------------------------------------------ as rotas


@pytest.mark.asyncio
async def test_a_lista_de_cada_area_e_propria(client: AsyncClient, auth_as, cenario):
    c = cenario
    auth_as(c["admin"])
    vendas = await client.post("/api/pricing/tarefas", json=_corpo(c))
    assert vendas.status_code == 201, vendas.text
    assert vendas.json()["area"] == "vendas"
    estoque = await client.post(
        "/api/pricing/tarefas", json=_corpo(c, area="estoque", tarefa="Conferir o estoque")
    )
    assert estoque.status_code == 201, estoque.text
    assert estoque.json()["area"] == "estoque"

    # Sem o parâmetro: a Vendas, como antes (a tarefa do Estoque não aparece).
    r = await client.get("/api/pricing/tarefas")
    assert [t["tarefa"] for t in r.json()] == [TAREFA]
    r = await client.get("/api/pricing/tarefas", params={"area": "vendas"})
    assert [t["tarefa"] for t in r.json()] == [TAREFA]
    r = await client.get("/api/pricing/tarefas", params={"area": "estoque"})
    assert [(t["tarefa"], t["area"]) for t in r.json()] == [("Conferir o estoque", "estoque")]
    r = await client.get(
        "/api/pricing/tarefas", params={"area": "estoque", "dept": "celular"}
    )
    assert [t["tarefa"] for t in r.json()] == ["Conferir o estoque"]
    r = await client.get("/api/pricing/tarefas/opcoes", params={"area": "estoque", "dept": "celular"})
    assert r.status_code == 200
    assert {o["valor"] for o in r.json()["plataformas"]} >= {"amazon"}

    # A edição não muda a área (o campo não é da edição).
    r = await client.patch(
        f"/api/pricing/tarefas/{estoque.json()['id']}", json={"tarefa": "Outra", "area": "vendas"}
    )
    assert r.status_code == 200
    assert r.json()["area"] == "estoque"
    r = await client.get("/api/pricing/tarefas")
    assert [t["tarefa"] for t in r.json()] == [TAREFA]

    # Área que ainda não tem tela (ou que não existe): 422 nas leituras e no Incluir.
    # (M-722, M-724, M-730, M-728 e M-801: as 9 áreas do CHECK têm tela; sobra só o que não
    # existe.)
    for area in ("financeiro", "xyz", "ESTOQUE", "COMPRAS"):
        assert (await client.get("/api/pricing/tarefas", params={"area": area})).status_code == 422
        assert (
            await client.get("/api/pricing/resumo", params={"area": area, "dept": "celular"})
        ).status_code == 422
        r = await client.post("/api/pricing/tarefas", json=_corpo(c, area=area))
        assert r.status_code == 422
        assert r.json()["detail"] == "Área inválida."


def _estoquista(nome: str, *, vendas: list[int] | None = None, **permissions) -> object:
    """Quem abre o Estoque sem ser administrador: a tag de estoque e a permissão da aba."""
    u = _pessoa(nome, vendas=vendas, permissions={k: VER for k in permissions})
    u.stock_tags = ["mala"]
    return u


@pytest.mark.asyncio
async def test_estoque_e_de_quem_abre_o_estoque(client: AsyncClient, auth_as, cenario, db):
    c = cenario
    auth_as(c["admin"])
    await client.post("/api/pricing/tarefas", json=_corpo(c, area="estoque"))
    # Eduardo 12/12/2026 ("Em estoque é pro pessoal ver só movimentação"): abrir o Estoque não
    # basta; o Gerente do Estoque é da caixinha "Estoque — aba Gerente" do grupo (estoque_gerente).
    movimentacao = _estoquista("movimentacao", controle_estoque=True, estoque_gerente=True)
    produtos = _estoquista("produtos", estoque_produtos=True, estoque_gerente=True)
    so_movimentacao = _estoquista("so movimentacao", controle_estoque=True)
    so_produtos = _estoquista("so produtos", estoque_produtos=True)
    sem_tag = _pessoa(
        "sem tag",
        permissions={"controle_estoque": VER, "estoque_produtos": VER, "estoque_gerente": VER},
    )
    ninguem = _pessoa("ninguem", permissions={"margem": VER})
    # A caixinha sozinha (sem abrir o Estoque) também não abre o Gerente.
    so_caixinha = _estoquista("so caixinha", estoque_gerente=True)
    db.add_all(
        [movimentacao, produtos, so_movimentacao, so_produtos, sem_tag, ninguem, so_caixinha]
    )
    await db.commit()

    async def _le(area: str | None) -> tuple[int, int]:
        params = {"area": area} if area else {}
        lista = await client.get("/api/pricing/tarefas", params=params)
        resumo = await client.get("/api/pricing/resumo", params={**params, "dept": "celular"})
        return lista.status_code, resumo.status_code

    # O 403 nomeia a caixinha (até 12/12: "estoque").
    proibido = {"code": "forbidden", "resource": "estoque_gerente", "action": "view"}
    # Quem abre o Estoque (a Movimentação ou a Produtos, com tag) e tem a caixinha: a lista e o
    # Resumo do Estoque; não inclui (só o administrador). A Vendas continua com a permissão dela:
    # 403.
    for quem in (movimentacao, produtos):
        auth_as(quem)
        assert await _le("estoque") == (200, 200)
        assert await _le(None) == (403, 403)
        r = await client.post("/api/pricing/tarefas", json=_corpo(c, area="estoque"))
        assert r.status_code == 403
    # Quem vê a Vendas e não abre o Estoque (londres, so_tabela), quem abre o Estoque SEM a
    # caixinha (o pessoal do estoque de hoje), quem tem as permissões do Estoque sem tag, quem tem
    # só a caixinha e quem não tem nada: 403 nas leituras do Estoque.
    fora = (c["londres"], c["so_tabela"], so_movimentacao, so_produtos, sem_tag, so_caixinha)
    for quem in (*fora, ninguem):
        auth_as(quem)
        for caminho in ("/api/pricing/tarefas", "/api/pricing/resumo"):
            r = await client.get(caminho, params={"area": "estoque", "dept": "celular"})
            assert r.status_code == 403, (quem.name, caminho)
            assert r.json()["detail"] == proibido
        r = await client.get(
            "/api/pricing/tarefas/opcoes", params={"area": "estoque", "dept": "celular"}
        )
        assert r.status_code == 403
    # A Vendas fica como antes: londres lê as duas, so_tabela só o Resumo (o 403 de antes).
    auth_as(c["londres"])
    assert await _le(None) == (200, 200)
    auth_as(c["so_tabela"])
    r = await client.get("/api/pricing/tarefas")
    assert r.json()["detail"] == {
        "code": "forbidden",
        "resource": "tabela_precos_tarefas",
        "action": "view",
    }
    assert (await client.get("/api/pricing/resumo", params={"dept": "celular"})).status_code == 200
    # O administrador lê sempre pela API (liberado ou não no ERP).
    auth_as(c["admin"])
    assert await _le("estoque") == (200, 200)
    # M-730: quem só tem a Margem vê o Atendimento (toda pessoa ativa, menos o operador de
    # estoque) e lê o Resumo dele: a linha que não é dele dá 404, como nas outras áreas.
    auth_as(ninguem)
    r = await client.patch(f"/api/pricing/resumo/{uuid.uuid4()}/melhoria", json={"melhoria": "x"})
    assert r.status_code == 404
    # Sem Resumo de nenhuma área (o operador de estoque sem permissão nenhuma): o 403 de antes.
    sem_resumo = _pessoa("sem resumo")
    sem_resumo.stock_tags = ["mala"]
    db.add(sem_resumo)
    await db.commit()
    auth_as(sem_resumo)
    r = await client.patch(f"/api/pricing/resumo/{uuid.uuid4()}/melhoria", json={"melhoria": "x"})
    assert r.status_code == 403
    assert r.json()["detail"] == {"code": "forbidden", "resource": "tabela_precos", "action": "view"}


@pytest.mark.asyncio
async def test_o_resumo_e_a_melhoria_de_cada_area(
    client: AsyncClient, auth_as, cenario, db, monkeypatch
):
    from app.config import get_settings

    c = cenario
    # heisenberg abre o ERP (liberado); outro administrador, não. estoquista: equipe 2, abre o
    # Estoque e tem a caixinha do Gerente (Eduardo 12/12); sem_caixinha: equipe 2, abre o Estoque,
    # sem ela.
    monkeypatch.setattr(get_settings(), "erp_usuarios", c["admin"].email)
    fora_do_erp = _pessoa("outro admin", role=c["admin"].role)
    estoquista = _estoquista(
        "estoquista", vendas=[102], controle_estoque=True, estoque_gerente=True
    )
    sem_caixinha = _estoquista("sem caixinha", vendas=[102], controle_estoque=True)
    db.add_all([fora_do_erp, estoquista, sem_caixinha])
    await db.commit()
    auth_as(c["admin"])
    ids = {}
    for area in ("vendas", "estoque"):
        r = await client.post("/api/pricing/tarefas", json=_corpo(c, area=area, tarefa=f"t {area}"))
        ids[area] = r.json()["id"]
    contas = {x.nome: x for x in await svc.contas_do_departamento(db, c["celular"].id)}
    quando = datetime(2026, 12, 10, 12, tzinfo=UTC)
    for area, tid in ids.items():
        t = await db.get(PricingTarefa, uuid.UUID(tid))
        await disparo.gravar_resultados(
            disparo.TarefaDoDisparo.de(t),
            executada_em=quando,
            resultados=[disparo.ResultadoDaConta(contas["atlas"], False, "Não cobrada", "x")],
        )
    await db.commit()
    linhas = {
        r.tarefa: r
        for r in (
            await db.execute(select(PricingTarefaResumo).execution_options(populate_existing=True))
        ).scalars()
    }
    assert {k: v.area for k, v in linhas.items()} == {"t vendas": "vendas", "t estoque": "estoque"}

    r = await client.get("/api/pricing/resumo", params={"dept": "celular"})
    assert [x["tarefa"] for x in r.json()["linhas"]] == ["t vendas"]
    r = await client.get("/api/pricing/resumo", params={"dept": "celular", "area": "estoque"})
    assert [(x["tarefa"], x["area"]) for x in r.json()["linhas"]] == [("t estoque", "estoque")]

    # O sino: o da Vendas leva ao Resumo do centro (como antes); o do Estoque, ao Gerente do Estoque.
    avisos = (
        await db.execute(
            select(Alert).where(Alert.type == AlertType.TABELA_PRECOS_MELHORIA)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    links = {(a.payload or {}).get("resumo_id"): (a.payload or {}).get("link") for a in avisos}
    assert links[str(linhas["t vendas"].id)] == "/pricing/resumo?dept=celular"
    assert links[str(linhas["t estoque"].id)] == "/erp-produtos?gerente=resumo"
    # Vendas como antes: o sino dos administradores + o pessoal de quem é da equipe da linha e lê
    # o Resumo da Vendas (israel, equipe 2). Estoque: só quem vê o Gerente do Estoque, um aviso
    # pessoal para cada — o administrador liberado e o estoquista da equipe 2 com a caixinha; nem o
    # sino de todos os administradores, nem o outro administrador, nem o israel, nem quem abre o
    # Estoque sem a caixinha (Eduardo 12/12).
    def _de(k: str) -> set:
        return {
            str(a.user_id) if a.user_id else a.escopo
            for a in avisos
            if (a.payload or {}).get("resumo_id") == str(linhas[k].id)
        }

    assert _de("t vendas") == {"adm", str(c["israel"].id)}
    assert _de("t estoque") == {str(c["admin"].id), str(estoquista.id)}
    # A mensagem diz onde procurar fora da Vendas; a da Vendas fica como antes.
    for a in avisos:
        if (a.payload or {}).get("resumo_id") == str(linhas["t estoque"].id):
            assert a.message.startswith("Estoque › Gerente · "), a.message
        else:
            assert not a.message.startswith("Estoque"), a.message

    # Sem a caixinha, nem a linha do Estoque nem a da Vendas (não lê o Resumo de nenhuma área): 403.
    auth_as(sem_caixinha)
    for k in ("t estoque", "t vendas"):
        r = await client.patch(
            f"/api/pricing/resumo/{linhas[k].id}/melhoria", json={"melhoria": "conferir antes"}
        )
        assert r.status_code == 403, (k, r.text)
    # A melhoria: cada um grava na linha da área cujo Resumo abre; a outra fica fora da cerca (404).
    casos = ((c["israel"], "t vendas", "t estoque"), (estoquista, "t estoque", "t vendas"))
    for quem, sim, nao in casos:
        auth_as(quem)
        r = await client.patch(
            f"/api/pricing/resumo/{linhas[sim].id}/melhoria", json={"melhoria": "conferir antes"}
        )
        assert r.status_code == 200, r.text
        assert r.json()["area"] == linhas[sim].area
        r = await client.patch(
            f"/api/pricing/resumo/{linhas[nao].id}/melhoria", json={"melhoria": "conferir antes"}
        )
        assert r.status_code == 404


def test_regras_das_areas():
    # M-723: + a Conciliação (tests/test_gerentes_conciliacao_m723.py).
    assert gerentes.AREAS_COM_TELA[:2] == ("vendas", "estoque")
    assert gerentes.REGRAS["estoque"].tarefas is gerentes.ve_o_gerente_do_estoque
    assert gerentes.REGRAS["estoque"].resumo is gerentes.ve_o_gerente_do_estoque
    assert gerentes.aviso_so_quem_ve("estoque") and not gerentes.aviso_so_quem_ve("vendas")
    assert not gerentes.ve_o_resumo_da_linha("xyz")(None)
    assert disparo.link_do_resumo("eletro") == "/pricing/resumo?dept=eletro"
    assert disparo.link_do_resumo(None) == "/pricing/resumo"
    assert disparo.link_do_resumo("eletro", "vendas") == "/pricing/resumo?dept=eletro"
    assert disparo.link_do_resumo("eletro", "estoque") == "/erp-produtos?gerente=resumo"


def test_historico_grava_o_gerente_de_cada_area():
    """O Gerente embutido é a página /gerente para todas as telas: o Histórico guarda a área e
    mostra "<tela> › Gerente" (antes caía em "Vendas", pela API /api/pricing)."""
    from app.historico import nomes
    from app.historico.middleware import _pagina

    def _ref(url: str) -> dict:
        return {"headers": [(b"referer", url.encode())]}

    com_area = _pagina(_ref("https://davinci.x/gerente?area=estoque&aba=resumo"))
    assert com_area == "/gerente?area=estoque"
    assert nomes.tela_da_pagina("/gerente?area=estoque") == "Estoque › Gerente"
    assert nomes.tela_da_pagina("/gerente?area=conciliacao") == "Conciliação › Gerente"
    assert _pagina(_ref("https://davinci.x/gerente?area=xyz")) == "/gerente"
    assert nomes.tela_da_pagina("/gerente") == "Gerente"
    assert set(nomes.GERENTE_DAS_AREAS) == set(AREAS)
    # As outras páginas, como antes.
    assert _pagina(_ref("https://davinci.x/pricing/tarefas?dept=celular")) == "/pricing/tarefas"
    assert nomes.tela_da_pagina("/pricing/tarefas") == "Vendas"
