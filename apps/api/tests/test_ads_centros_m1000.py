"""M-1000 (Prévia 179, 17/12/2026): Vendas › Ads só com os centros de custo da pessoa.

O dono: "esse usuario tem acesso apenas ao centro de custo eletro, e esta vendo todos os centro de
custo em ads. corrigir". Com a cerca (users.centros_custo, centro_custo_acesso.da_pessoa):

  • Resumo e Excel: sem `centros=`, só os centros dela (com um só, o Geral é o dele e a tela e o
    Excel não mostram a coluna); pedido de fora ignorado e, sem sobrar nenhum, 403; `centros=`
    também pelo slug (eletro, celular, mala), para todo mundo;
  • /contas, /contas/integracoes, o Horário (a lista e os horários de cada conta): só as contas
    com tabela em Contas num centro dela; gravar conta de fora, 403;
  • as rodadas: o placar, as coletas e o relatório (a tela e os arquivos) só com as contas e os
    grupos dela, com os totais e o Geral refeitos; sem cerca, o relatório sai inteiro.
Administrador, NULL e quem tem todos os centros: como antes.
Números e nomes INVENTADOS.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import select, text

from app.models import (
    CentroCusto,
    ConferenciaShopeeConta,
    ConferenciaShopeeExecucao,
    Integration,
    MarketingAccount,
    MarketingSchedule,
    Segment,
    UserRole,
)
from app.services import centro_custo_acesso as cca
from app.services.conferencia_shopee import cerca, resumo_excel
from app.services.marketing import horarios_contas as hc
from tests.test_conferencia_m423 import _loja
from tests.test_conferencia_resumo import AGORA, _numeros, _rodada
from tests.test_conferencia_resumo import admin as admin  # noqa: PLC0414 (o fixture)

pytestmark = pytest.mark.asyncio

API = "/api/marketing/conferencia-shopee"
HORARIO = "/api/marketing/horarios"
FORA = {"detail": {"code": cca.CODE_FORA, "message": cca.MSG_FORA}}
MARKETING = {"marketing": {"view": True, "edit": True}}


@pytest.fixture(scope="module", autouse=True)
def _monta_router():
    """O main.py só monta o Marketing com `enable_marketing` (os testes não ligam)."""
    from app.main import app
    from app.routers import marketing, marketing_conferencia, marketing_conferencia_excel

    caminhos = {getattr(r, "path", "") for r in app.routes}
    for router, caminho in (
        (marketing_conferencia_excel.router, f"{API}/resumo.xlsx"),
        (marketing_conferencia.router, f"{API}/resumo"),
        (marketing.router, HORARIO),
    ):
        if caminho not in caminhos:
            app.include_router(router)


@pytest.fixture(autouse=True)
async def _limpa(db):
    """As contas de Ads e os horários não estão na limpeza do conftest."""

    async def wipe():
        for tbl in ("marketing_metrics", "marketing_schedules", "marketing_accounts"):
            await db.execute(text(f"DELETE FROM {tbl}"))  # noqa: S608
        await db.commit()
        hc.limpar_cache()

    await wipe()
    yield
    await wipe()


@pytest.fixture
async def cena(db, admin):
    """Shopee: Barbosa (Celular + Eletro), Kia (Celular), Vortan (Mala), Eletrinha (só Eletro,
    fora da conferência) e Solta (sem tabela em Contas); uma rodada pronta. ML: uma conta de
    Eletro e uma de Mala. As contas de Ads da Shopee casam pelo nome."""
    lojas = {"Barbosa": await _loja(db, admin, "shopee", "Barbosa", "Celular", "Eletro")}
    lojas["Kia"] = await _loja(db, admin, "shopee", "Kia", "Celular")
    await _loja(db, admin, "shopee", "Vortan", "Mala")
    await _loja(db, admin, "shopee", "Eletrinha", "Eletro", ativo=False)
    await _loja(db, admin, "shopee", "Solta")
    await _loja(db, admin, "ml", "MlEletro", "Eletro", bling="71")
    await _loja(db, admin, "ml", "MlMala", "Mala", bling="72")
    await _rodada(
        db,
        "shopee",
        datetime(2026, 12, 2, 17, 2, tzinfo=UTC),
        Barbosa=_numeros(vendas=2000.0, eletro=600.0),
        Kia=lambda i: _numeros(vendas=1000.0 if i == 0 else 500.0)(i),
        Vortan=_numeros(vendas=300.0, ads=(100, 0, 0.0, 0.0, 0)),
    )
    ads = {}
    for nome in ("Barbosa", "Kia", "Vortan"):
        ads[nome] = MarketingAccount(
            name=nome, platform="shopee", department="geral", acos_target=7.0, agent_enabled=False
        )
    db.add_all(ads.values())
    await db.flush()
    for a in ads.values():
        db.add(MarketingSchedule(account_id=a.id, day_of_week=0, start_hour=9, end_hour=12))
    await db.commit()
    centros = dict((await db.execute(select(CentroCusto.nome, CentroCusto.id))).all())
    raizes = dict((await db.execute(select(Segment.slug, Segment.id))).all())
    contas = dict(
        (
            await db.execute(
                select(ConferenciaShopeeConta.nome, ConferenciaShopeeConta.id).where(
                    ConferenciaShopeeConta.plataforma == "shopee"
                )
            )
        ).all()
    )
    execucao = (await db.execute(select(ConferenciaShopeeExecucao))).scalar_one()
    return {
        "centros": centros,
        "raizes": raizes,
        "contas": contas,
        "lojas": lojas,
        "ads": ads,
        "ex": execucao,
    }


async def _pessoa(db, make_user, auth_as, cena, *centros: str | None):
    """Uma pessoa com Marketing (ver e editar) e só estes centros (None = NULL, todos)."""
    u = await make_user(role=UserRole.USER, permissions=MARKETING)
    u.centros_custo = None if centros == (None,) else [str(cena["centros"][c]) for c in centros]
    await db.commit()
    auth_as(u)
    return u


async def _resumo(client, **params) -> tuple[int, dict]:
    r = await client.get(f"{API}/resumo", params=params)
    return r.status_code, r.json()


def _por_nome(corpo: dict, chave: str = "vendas_periodo") -> dict:
    """{nome do centro (ou Geral): os 4 períodos} de uma linha."""
    colunas = {**{c["nome"]: c["id"] for c in corpo["centros"]}, "Geral": "geral"}
    linha = next(x for x in corpo["linhas"] if x["chave"] == chave)
    return {nome: [p[c] for p in linha["valores"]] for nome, c in colunas.items()}


def _celulas(conteudo: bytes) -> list[list]:
    ws = load_workbook(BytesIO(conteudo))["Resumo"]
    return [[c.value for c in linha] for linha in ws.iter_rows()]


# ───────────────────────────────────────────────────────────── Resumo e Excel


async def test_resumo_so_eletro_sem_centros_so_o_dele(client, db, make_user, auth_as, cena):
    ids = cena["raizes"]
    # O administrador, pedindo só o Eletro (como a tela de hoje, com o filtro dele).
    s, so_eletro = await _resumo(client, centros=str(ids["eletro"]))
    assert s == 200
    await _pessoa(db, make_user, auth_as, cena, "Eletro")
    s, corpo = await _resumo(client)
    assert s == 200
    assert [c["nome"] for c in corpo["centros"]] == ["Eletro"]
    assert corpo == so_eletro
    # O Geral é só o dele (a tela e o Excel não mostram a coluna com um centro só).
    assert _por_nome(corpo) == {"Eletro": [600.0] * 4, "Geral": [600.0] * 4}
    assert corpo["fora"] == []
    # Pelo slug e pelo id, sozinho ou com um de fora: o mesmo; o de fora é ignorado.
    for centros in ("eletro", str(ids["eletro"]), f"{ids['celular']},eletro", "mala,eletro"):
        assert await _resumo(client, centros=centros) == (200, corpo), centros
    # Só de fora (pelo id ou pelo slug, um ou dois): 403.
    for centros in (str(ids["celular"]), "celular", "celular,mala", f"{ids['mala']}"):
        assert await _resumo(client, centros=centros) == (403, FORA), centros
    # Vazio continua nenhum (só a Métrica); nas outras plataformas e modos, a mesma cerca.
    s, nenhum = await _resumo(client, centros="")
    assert (s, nenhum["centros"]) == (200, [])
    for plataforma, modo in (("ml", "semanal"), ("amazon", "mensal"), ("tiktok", "diario")):
        s, outro = await _resumo(client, plataforma=plataforma, modo=modo)
        assert (s, [c["nome"] for c in outro["centros"]]) == (200, ["Eletro"]), plataforma


async def test_resumo_com_dois_centros_soma_so_os_dois(client, db, make_user, auth_as, cena):
    ids = cena["raizes"]
    s, admin_dois = await _resumo(client, centros=f"{ids['celular']},{ids['eletro']}")
    assert s == 200
    await _pessoa(db, make_user, auth_as, cena, "Celular", "Eletro")
    s, corpo = await _resumo(client)
    assert s == 200 and corpo == admin_dois
    assert _por_nome(corpo) == {
        "Celular": [1900.0, 1900.0, 1900.0, 2400.0],
        "Eletro": [600.0] * 4,
        "Geral": [2500.0, 2500.0, 2500.0, 3000.0],
    }
    # Um dos dela e um de fora: só o dela.
    s, so_celular = await _resumo(client, centros="celular,mala")
    assert (s, [c["nome"] for c in so_celular["centros"]]) == (200, ["Celular"])


@pytest.mark.parametrize("quem", ["admin", "null", "todos"])
async def test_resumo_sem_cerca_como_antes(client, db, make_user, auth_as, cena, quem):
    ids = cena["raizes"]
    s, antes = await _resumo(client)
    assert [c["nome"] for c in antes["centros"]] == ["Celular", "Eletro", "Mala"]
    if quem != "admin":
        centros = (None,) if quem == "null" else ("Celular", "Eletro", "Mala")
        await _pessoa(db, make_user, auth_as, cena, *centros)
    assert await _resumo(client) == (200, antes)
    # Qualquer centro, pelo id ou pelo slug (o pedido de fora não existe para quem não tem cerca).
    s, pelo_id = await _resumo(client, centros=f"{ids['celular']},{ids['mala']}")
    assert s == 200 and [c["nome"] for c in pelo_id["centros"]] == ["Celular", "Mala"]
    assert await _resumo(client, centros="mala,celular") == (200, pelo_id)
    # Id que não é centro: nenhum, como antes.
    s, nada = await _resumo(client, centros="nada")
    assert (s, nada["centros"]) == (200, [])


async def test_excel_igual_ao_resumo(client, db, make_user, auth_as, cena, monkeypatch):
    from app.routers import marketing_conferencia_excel as rota

    monkeypatch.setattr(rota, "_agora", lambda: AGORA)
    await _pessoa(db, make_user, auth_as, cena, "Eletro")
    for params in ({}, {"centros": "eletro"}, {"centros": "celular,eletro"}):
        s, corpo = await _resumo(client, **params)
        assert s == 200
        r = await client.get(f"{API}/resumo.xlsx", params=params)
        assert r.status_code == 200, r.text
        celulas = _celulas(r.content)
        assert celulas == _celulas(resumo_excel.excel(corpo))
        cabecalho = {v for linha in celulas[:3] for v in linha if isinstance(v, str)}
        assert "Eletro" in cabecalho and not cabecalho & {"Celular", "Mala", "Geral"}, cabecalho
    r = await client.get(f"{API}/resumo.xlsx", params={"centros": "celular"})
    assert (r.status_code, r.json()) == (403, FORA)


# ───────────────────────────────────────────────────────────── contas e Horário


async def test_contas_so_as_dos_centros_dela(client, db, make_user, auth_as, cena):
    def nomes(r):
        assert r.status_code == 200, r.text
        return sorted(c["nome"] for c in r.json())

    url = f"{API}/contas"
    todas = nomes(await client.get(url, params={"sem_cadastro": "true"}))
    assert todas == ["Barbosa", "Eletrinha", "Kia", "Solta", "Vortan"]
    integ_todas = await client.get(f"{url}/integracoes", params={"plataforma": "ml"})
    assert sorted(i["nome"] for i in integ_todas.json()) == ["MlEletro", "MlMala"]

    await _pessoa(db, make_user, auth_as, cena, "Eletro")
    assert nomes(await client.get(url, params={"sem_cadastro": "true"})) == [
        "Barbosa",
        "Eletrinha",
    ]
    assert nomes(await client.get(url)) == ["Barbosa", "Eletrinha"]
    assert nomes(await client.get(url, params={"plataforma": "ml"})) == ["MlEletro"]
    integ = await client.get(f"{url}/integracoes", params={"plataforma": "ml"})
    assert [i["nome"] for i in integ.json()] == ["MlEletro"]

    # Gravar: a conta dela passa; a de fora (e a sem tabela), 403, sem mudar nada.
    contas = cena["contas"]
    r = await client.put(f"{url}/{contas['Barbosa']}", json={"observacao": "ok"})
    assert r.status_code == 200 and r.json()["observacao"] == "ok", r.text
    for nome in ("Kia", "Solta"):
        r = await client.put(f"{url}/{contas[nome]}", json={"ativo": False})
        assert (r.status_code, r.json()) == (403, FORA), nome
        conta = await db.get(ConferenciaShopeeConta, contas[nome], populate_existing=True)
        assert conta.ativo is True
    # Pôr na conferência pela loja: a de fora, 403.
    r = await client.post(
        url, json={"plataforma": "shopee", "store_info_id": str(cena["lojas"]["Kia"].id)}
    )
    assert (r.status_code, r.json()) == (403, FORA)

    # ML: ligar a conta dela à integração ou à loja do Bling de uma conta de fora (a Mala), 403
    # sem mudar nada (daria a ela o Ads e as vendas da Mala); as dela, ok.
    ml = dict(
        (
            await db.execute(
                select(ConferenciaShopeeConta.nome, ConferenciaShopeeConta.id).where(
                    ConferenciaShopeeConta.plataforma == "ml"
                )
            )
        ).all()
    )
    integ = dict((await db.execute(select(Integration.name, Integration.id))).all())
    for corpo in ({"integration_id": str(integ["MlMala"])}, {"bling_loja_id": "72"}):
        r = await client.put(f"{url}/{ml['MlEletro']}", json=corpo)
        assert (r.status_code, r.json()) == (403, FORA), corpo
    conta = await db.get(ConferenciaShopeeConta, ml["MlEletro"], populate_existing=True)
    assert (conta.integration_id, conta.bling_loja_id) == (integ["MlEletro"], "71")
    r = await client.put(
        f"{url}/{ml['MlEletro']}",
        json={"integration_id": str(integ["MlEletro"]), "bling_loja_id": "71", "ordem": 3},
    )
    assert r.status_code == 200 and r.json()["ordem"] == 3, r.text


async def test_horario_so_as_contas_dela(client, db, make_user, auth_as, cena):
    ads = cena["ads"]

    async def lista():
        r = await client.get(HORARIO, params={"platform": "shopee"})
        assert r.status_code == 200, r.text
        return [(c["nome"], c["horario_id"]) for c in r.json()["contas"]]

    async def antiga():
        r = await client.get(f"{HORARIO}/contas", params={"platform": "shopee"})
        assert r.status_code == 200, r.text
        return [c["name"] for c in r.json()["contas"]]

    assert await lista() == [
        ("Barbosa", str(ads["Barbosa"].id)),
        ("Eletrinha", None),
        ("Kia", str(ads["Kia"].id)),
        ("Vortan", str(ads["Vortan"].id)),
    ]
    assert await antiga() == ["Barbosa", "Kia", "Vortan"]

    await _pessoa(db, make_user, auth_as, cena, "Eletro")
    assert await lista() == [("Barbosa", str(ads["Barbosa"].id)), ("Eletrinha", None)]
    assert await antiga() == ["Barbosa"]
    # O horário de cada conta: a dela abre e grava; a de fora, 403 (ler, mapa, gravar e copiar).
    dela, kia = ads["Barbosa"].id, ads["Kia"].id
    assert (await client.get(f"/api/marketing/schedules/{dela}")).status_code == 200
    assert (await client.get(f"/api/marketing/schedules/{dela}/heatmap")).status_code == 200
    novo = [{"day_of_week": 1, "start_hour": 8, "end_hour": 10}]
    r = await client.put(f"/api/marketing/schedules/{dela}", json=novo)
    assert r.status_code == 200, r.text
    for metodo, caminho, corpo in (
        ("GET", f"/api/marketing/schedules/{kia}", None),
        ("GET", f"/api/marketing/schedules/{kia}/heatmap", None),
        ("PUT", f"/api/marketing/schedules/{kia}", novo),
        ("POST", f"/api/marketing/schedules/{dela}/copy", {"target_account_id": str(kia)}),
        ("POST", f"/api/marketing/schedules/{kia}/copy", {"target_account_id": str(dela)}),
        ("GET", "/api/marketing/schedules/00000000-0000-0000-0000-000000000000", None),
    ):
        r = await client.request(metodo, caminho, json=corpo)
        assert (r.status_code, r.json()) == (403, FORA), caminho
    # A Kia continua com o horário dela; a Barbosa, com o gravado.
    horas = dict(
        (
            await db.execute(
                select(
                    MarketingSchedule.account_id, MarketingSchedule.start_hour
                ).execution_options(populate_existing=True)
            )
        ).all()
    )
    assert horas == {dela: 8, kia: 9, ads["Vortan"].id: 9}


async def test_horario_do_administrador_como_antes(client, cena):
    kia = cena["ads"]["Kia"].id
    assert (await client.get(f"/api/marketing/schedules/{kia}")).status_code == 200
    r = await client.get("/api/marketing/schedules/00000000-0000-0000-0000-000000000000")
    assert (r.status_code, r.json()) == (200, [])


# ───────────────────────────────────────────────────────────── rodadas e arquivos


async def test_rodada_so_com_as_contas_dela(client, db, make_user, auth_as, cena):
    ex = cena["ex"]
    inteiro = ex.relatorio
    r = await client.get(f"{API}/execucoes", params={"plataforma": "shopee"})
    assert r.json()[0]["resumo"] == {"contas": 3, "ok": 3, "sem_dados": 0}
    detalhe = (await client.get(f"{API}/execucoes/{ex.id}")).json()
    assert detalhe["relatorio"] == json.loads(json.dumps(inteiro))
    assert sorted(c["nome"] for c in detalhe["coletas"]) == ["Barbosa", "Kia", "Vortan"]

    await _pessoa(db, make_user, auth_as, cena, "Eletro")
    r = await client.get(f"{API}/execucoes", params={"plataforma": "shopee"})
    assert r.json()[0]["resumo"] == {"contas": 1, "ok": 1, "sem_dados": 0}
    detalhe = (await client.get(f"{API}/execucoes/{ex.id}")).json()
    assert [c["nome"] for c in detalhe["coletas"]] == ["Barbosa"]
    rel = detalhe["relatorio"]
    assert [g["chave"] for g in rel["grupos"]] == ["eletro"]
    assert [lin["conta"] for lin in rel["grupos"][0]["linhas"]] == ["Barbosa"]
    eletro = next(g for g in inteiro["grupos"] if g["chave"] == "eletro")
    assert rel["grupos"][0]["total"] == json.loads(json.dumps(eletro["total"]))
    assert rel["geral"]["semanas"] == rel["grupos"][0]["total"]["semanas"]
    assert rel["geral"]["contas"] == 1
    assert [s["vendas"] for s in rel["geral"]["semanas"]] == [600.0] * 4

    # Os arquivos: o JSON igual ao da tela; o Excel só com a coluna do Eletro, sem o Geral.
    r = await client.get(f"{API}/execucoes/{ex.id}/arquivo/json")
    assert r.status_code == 200 and r.json() == rel
    for fmt in ("csv", "md", "html"):
        r = await client.get(f"{API}/execucoes/{ex.id}/arquivo/{fmt}")
        assert r.status_code == 200, fmt
        # O HTML é só a planilha (sem o nome das contas); o CSV e o Markdown têm as linhas.
        assert ("Barbosa" in r.text) == (fmt != "html"), fmt
        assert "Kia" not in r.text and "Vortan" not in r.text, fmt
    r = await client.get(f"{API}/execucoes/{ex.id}/arquivo/xlsx")
    assert r.status_code == 200 and "-eletro-" in r.headers["content-disposition"]
    cabecalho = {v for linha in _celulas_relatorio(r.content) for v in linha if isinstance(v, str)}
    assert "Eletro" in cabecalho and not cabecalho & {"Celular", "Mala", "Geral"}
    assert "Kia" not in cabecalho and "Vortan" not in cabecalho
    r = await client.get(f"{API}/execucoes/{ex.id}/arquivo/xlsx", params={"grupo": "eletro"})
    assert r.status_code == 200
    for grupo in ("celular", "mala"):
        r = await client.get(f"{API}/execucoes/{ex.id}/arquivo/xlsx", params={"grupo": grupo})
        assert (r.status_code, r.json()) == (403, FORA), grupo
    # O relatório guardado não mudou.
    guardado = await db.get(ConferenciaShopeeExecucao, ex.id, populate_existing=True)
    assert guardado.relatorio == inteiro


async def test_rodada_de_quem_so_tem_mala(client, db, make_user, auth_as, cena):
    await _pessoa(db, make_user, auth_as, cena, "Mala")
    rel = (await client.get(f"{API}/execucoes/{cena['ex'].id}")).json()["relatorio"]
    assert [(g["chave"], [x["conta"] for x in g["linhas"]]) for g in rel["grupos"]] == [
        ("mala", ["Vortan"])
    ]
    assert [s["vendas"] for s in rel["geral"]["semanas"]] == [300.0] * 4


def _celulas_relatorio(conteudo: bytes) -> list[list]:
    wb = load_workbook(BytesIO(conteudo))
    return [[c.value for c in linha] for ws in wb for linha in ws.iter_rows()]


async def test_relatorio_da_cerca_com_tudo_e_o_mesmo(cena):
    """Com todas as contas e todos os grupos, os totais e o Geral refeitos batem com os do
    relatório: a conta é a mesma do cálculo."""
    rel = cena["ex"].relatorio
    contas = {lin["conta_id"] for g in rel["grupos"] for lin in g["linhas"]}
    assert cerca.relatorio_da_cerca(rel, contas, ("celular", "eletro", "mala")) == rel
    # Sem nenhuma conta: grupos vazios, Geral vazio, avisos vazios.
    vazio = cerca.relatorio_da_cerca(rel, set(), ("celular",))
    assert [(g["chave"], g["linhas"], g["total"]["contas"]) for g in vazio["grupos"]] == [
        ("celular", [], 0)
    ]
    assert vazio["geral"]["contas"] == 0
    assert all(v is None for s in vazio["geral"]["semanas"] for v in s.values())


async def test_relatorio_da_cerca_avisos_so_das_contas_dela():
    rel = {
        "semanas": [],
        "estados": {},
        "grupos": [],
        "geral": {"contas": 2, "sem_dados": 0, "semanas": []},
        "contas_sem_dados": [{"conta": "A"}, {"conta": "B"}],
        "afiliados_incompletos": [{"conta": "B"}],
        "divergencias": [{"conta": "A", "item_id": "1"}],
        "nao_atribuido_ads": [{"conta": "B", "gasto": 1.0}],
    }
    rel["grupos"] = [
        {
            "chave": "mala",
            "linhas": [{"conta_id": "1", "conta": "A", "status": "erro", "semanas": []}],
        },
        {
            "chave": "celular",
            "linhas": [{"conta_id": "2", "conta": "B", "status": "ok", "semanas": []}],
        },
    ]
    saida = cerca.relatorio_da_cerca(rel, {"1"}, ("mala", "celular"))
    assert saida["contas_sem_dados"] == [{"conta": "A"}]
    assert saida["afiliados_incompletos"] == []
    assert saida["divergencias"] == [{"conta": "A", "item_id": "1"}]
    assert saida["nao_atribuido_ads"] == []
    assert saida["geral"] == {"contas": 1, "sem_dados": 1, "semanas": []}
    # O Ads sem produto fica no Celular: com a conta B, só para quem tem o Celular.
    com_celular = cerca.relatorio_da_cerca(rel, {"2"}, ("celular", "eletro"))
    assert com_celular["nao_atribuido_ads"] == [{"conta": "B", "gasto": 1.0}]
    so_eletro = cerca.relatorio_da_cerca(rel, {"2"}, ("eletro",))
    assert so_eletro["nao_atribuido_ads"] == []
    assert so_eletro["afiliados_incompletos"] == [{"conta": "B"}]
