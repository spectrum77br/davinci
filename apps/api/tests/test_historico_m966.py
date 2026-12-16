"""M-966: o Histórico pelo grupo, os filtros no período inteiro e o Excel.

Regra do Eduardo (25/09/2026) que continua: administrador não vê só por ser administrador, e quem
não vê recebe o 404 de rota que não existe.
"""

# ruff: noqa: S105, S106  (senhas de teste, nada real)

import io
import uuid
from datetime import date, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

import pytest
from openpyxl import load_workbook

from app.config import get_settings
from app.historico import excel, lista
from app.models import HistoricoAcesso, HistoricoAlteracao, HistoricoEvento, UserRole
from app.security.jwt import issue_session_token

BRT = ZoneInfo("America/Sao_Paulo")
VE = {"usuarios_historico": {"view": True, "edit": False, "delete": False}}


def _logar(client, user) -> None:
    client.cookies.clear()
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


def _brt(dia: str, hora: str = "12:00:00") -> datetime:
    return datetime.fromisoformat(f"{dia}T{hora}").replace(tzinfo=BRT)


def _evento(db, quando, *mudancas, ator=None, **kw) -> HistoricoEvento:
    """`mudancas`: (operação, tabela, item) de cada alteração."""
    req = uuid.uuid4()
    base = {"ator_nome": "Sistema" if ator is None else "x@antigo.com", "metodo": "POST"}
    base |= {"rota": "/api/x", "caminho": "/api/x", "status": 200, "itens_texto": None}
    base |= {"via": "tela" if ator else "sistema"}
    e = HistoricoEvento(
        req_id=req, criado_em=quando, ator_id=ator.id if ator else None,
        n_alteracoes=len(mudancas), **(base | kw),
    )
    db.add(e)
    for operacao, tabela, item in mudancas:
        db.add(HistoricoAlteracao(req_id=req, tabela=tabela, operacao=operacao, item=item))
    return e


@pytest.fixture
async def cena(client, db, make_user):
    """Quem vê pelo grupo, e cinco eventos em 10, 11 e 12 de agosto de 2026."""
    ana = await make_user(role=UserRole.USER, permissions=VE)
    bia = await make_user(role=UserRole.USER)
    ana.name, bia.name = "Ana", "Bia"
    _evento(
        db, _brt("2026-08-10", "00:00:00"), ("U", "bancos", "Itaú"), ("U", "bancos", "Caixa"),
        ator=bia, tela="Cadastros › Banco",
    )
    _evento(
        db, _brt("2026-08-11", "09:30:15"), ator=ana, tela="Integrações › Sincronizações",
        acao="mandou puxar o estoque do Bling",
    )
    _evento(
        db, _brt("2026-08-11", "10:00:00"), ator=ana, tela=None,
        acao="enviou preço ao marketplace", status=502, itens_texto="dg053 · ML kia",
    )
    _evento(db, _brt("2026-08-12", "08:00:00"), acao="arquivou tarefas (12 de 30, M-100)",
            tela="Tarefas")
    _evento(db, _brt("2026-08-12", "23:59:59"), acao="arquivou tarefas (9 de 18, M-101)",
            tela="Cadastros › Usuários › Tarefas")
    await db.commit()
    ids = {"ana": str(ana.id), "bia": str(bia.id)}  # o client expira os objetos da sessão
    _logar(client, ana)
    return ids


AGOSTO = {"de": "2026-08-10", "ate": "2026-08-12"}


async def _ler(client, **params) -> dict:
    r = await client.get("/api/historico", params=AGOSTO | params)
    assert r.status_code == 200, r.text
    return r.json()


def _textos(dados: dict) -> list[str]:
    return [i["acao_texto"] for i in dados["items"]]


def _id(opcoes: list[dict], nome: str) -> str:
    [achado] = [o["id"] for o in opcoes if o["nome"] == nome]
    return achado


# --- quem vê -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_o_grupo_da_o_historico_mas_nao_os_envios_nem_a_lista(client, db, make_user):
    ana = await make_user(role=UserRole.USER, permissions=VE)
    _logar(client, ana)
    r = await client.get("/api/historico")
    assert r.status_code == 200
    assert r.json()["pode_gerenciar"] is False
    assert (await client.get("/api/historico/excel", params=AGOSTO)).status_code == 200
    me = (await client.get("/api/auth/me")).json()
    assert me["historico"] is True
    assert "historico_threema" not in me
    inexistente = await client.get("/api/nao-existe-mesmo")
    for caminho in ("threema", "threema?dias=0", "acesso"):
        r = await client.get(f"/api/historico/{caminho}")
        assert (r.status_code, r.json()) == (404, inexistente.json()), caminho
    r = await client.put(f"/api/historico/acesso/{uuid.uuid4()}", json={"liberado": True})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_quem_esta_na_lista_ve_tudo_sem_o_grupo(client, db, make_user):
    eu = await make_user(role=UserRole.ADMIN)
    db.add(HistoricoAcesso(user_id=eu.id, pode_gerenciar=False))
    await db.commit()
    _logar(client, eu)
    me = (await client.get("/api/auth/me")).json()
    assert (me["historico"], me["historico_threema"]) == (True, True)
    assert (await client.get("/api/historico/threema")).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "permissions",
    [{}, {"usuarios_historico": None}, {"usuarios_historico": {"view": False}},
     {"usuarios": {"view": True, "edit": True, "delete": True}}],
)
async def test_administrador_sem_a_caixinha_nao_sabe_que_existe(client, make_user, permissions):
    """404 em tudo, até com parâmetro errado (o 422 entregaria que a rota existe)."""
    _logar(client, await make_user(role=UserRole.ADMIN, permissions=permissions))
    inexistente = await client.get("/api/nao-existe-mesmo")
    for caminho in (
        "/api/historico", "/api/historico?dias=9999", "/api/historico?de=x",
        "/api/historico/excel", "/api/historico/excel?de=2020-01-01&ate=2026-01-01",
        "/api/historico/excel?ator=x", "/api/historico/threema", "/api/historico/1",
    ):
        r = await client.get(caminho)
        assert (r.status_code, r.json()) == (404, inexistente.json()), caminho
    me = (await client.get("/api/auth/me")).json()
    assert "historico" not in me and "historico_threema" not in me


@pytest.mark.asyncio
async def test_sem_login_o_excel_tambem_e_404(client):
    assert (await client.get("/api/historico/excel", params=AGOSTO)).status_code == 404


# --- período -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_de_e_ate_sao_dias_de_brasilia_e_os_dois_entram(client, cena):
    assert (await _ler(client))["total"] == 5
    assert (await _ler(client, de="2026-08-10", ate="2026-08-10"))["total"] == 1  # 00:00:00
    assert (await _ler(client, de="2026-08-12", ate="2026-08-12"))["total"] == 2  # até 23:59:59
    assert (await _ler(client, de="2026-08-11", ate="2026-08-11"))["total"] == 2


@pytest.mark.parametrize(
    ("de", "ate", "erro"),
    [
        ("2026-01-01", "2027-01-02", "No máximo 366 dias."),
        ("2026-08-12", "2026-08-11", "O Até vem antes do De."),
        ("12/08/2026", "2026-08-12", "Data inválida."),
        ("2026-02-30", "2026-08-12", "Data inválida."),
        ("0001-01-01", None, "Data inválida."),
        (None, "9999-12-31", "Data inválida."),
    ],
)
@pytest.mark.asyncio
async def test_periodo_errado_e_400_com_a_frase(client, cena, de, ate, erro):
    params = {k: v for k, v in {"de": de, "ate": ate}.items() if v}
    r = await client.get("/api/historico", params=params)
    assert (r.status_code, r.json()["detail"]) == (400, erro)
    r = await client.get("/api/historico/excel", params=params)
    esperado = erro if de and ate else "Escolha o De e o Até."
    assert (r.status_code, r.json()["detail"]) == (400, esperado)


def test_366_dias_passam_e_meio_periodo_se_completa():
    p = lista.periodo(7, "2026-01-01", "2027-01-01")
    assert (p.ate - p.de).days == 365
    so_ate = lista.periodo(7, None, "2026-08-12")
    assert (so_ate.ate - so_ate.de).days == 365
    hoje = datetime.now(BRT).date()
    ontem = hoje - timedelta(days=1)
    assert lista.periodo(7, ontem.isoformat(), None) == lista.Periodo(ontem, hoje)
    semana = lista.Periodo(hoje - timedelta(days=6), hoje, aberto=True)
    assert lista.periodo(7, None, None) == semana
    # a virada do dia é a de Brasília
    dia = date(2026, 8, 10)
    assert lista.Periodo(dia, dia).inicio == _brt("2026-08-10", "00:00:00")


# --- a linha ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_linha_pronta_com_os_nomes_de_hoje(client, cena):
    dados = await _ler(client)
    assert _textos(dados) == [
        "arquivou tarefas (9 de 18, M-101)",
        "arquivou tarefas (12 de 30, M-100)",
        "enviou preço ao marketplace · dg053 · ML kia · terminou com erro",
        "mandou puxar o estoque (Sincronizações)",
        "alterou bancos · Itaú · +1 alteração",
    ]
    assert [i["ator"] for i in dados["items"]] == ["Sistema", "Sistema", "Ana", "Ana", "Bia"]
    assert [i["tela"] for i in dados["items"]] == [
        "Cadastros › Usuários › Tarefas",
        "Cadastros › Usuários › Tarefas",
        None,
        "Cadastros › Integrações › Sincronizações",
        "Cadastros › Banco",
    ]
    puxou = dados["items"][3]
    assert puxou["acao"] == "mandou puxar o estoque (Sincronizações)"
    detalhe = (await client.get(f"/api/historico/{puxou['id']}")).json()
    assert detalhe["tela"] == "Cadastros › Integrações › Sincronizações"
    assert detalhe["acao"] == detalhe["acao_texto"] == "mandou puxar o estoque (Sincronizações)"


# --- filtros no período inteiro ------------------------------------------------------


@pytest.mark.asyncio
async def test_as_opcoes_sao_do_periodo_inteiro(client, cena):
    dados = await _ler(client, limit=1)
    assert len(dados["items"]) == 1
    assert dados["atores"] == [
        {"id": cena["ana"], "nome": "Ana"},
        {"id": cena["bia"], "nome": "Bia"},
        {"id": "sistema", "nome": "Sistema"},
    ]
    assert [x["nome"] for x in dados["locais"]] == [
        "Cadastros › Banco",
        "Cadastros › Integrações › Sincronizações",
        "Cadastros › Usuários › Tarefas",
        "(em branco)",
    ]
    assert dados["locais"][-1]["id"] == "em_branco"
    # a frase do Sistema vale até o 1º " (", e as duas viram uma opção só
    assert [x["nome"] for x in dados["acoes"]] == [
        "alterou bancos",
        "arquivou tarefas",
        "enviou preço ao marketplace",
        "mandou puxar o estoque (Sincronizações)",
    ]
    # os filtros da tela de antes
    assert [p["nome"] for p in dados["pessoas"]] == ["Ana", "Bia"]
    assert "Cadastros › Usuários › Tarefas" in dados["telas"]
    # filtrar não encolhe as opções
    menos = await _ler(client, sem_ator="sistema", busca="nada-disso")
    assert menos["total"] == 0
    assert {k: menos[k] for k in ("atores", "locais", "acoes")} == {
        k: dados[k] for k in ("atores", "locais", "acoes")
    }


@pytest.mark.asyncio
async def test_desmarcar_tira_do_periodo_inteiro(client, cena):
    d = await _ler(client)

    async def total(**sem) -> int:
        return (await _ler(client, **sem))["total"]

    assert await total(sem_ator="sistema") == 3
    assert await total(sem_ator=cena["ana"]) == 3
    assert await total(sem_ator=f"{cena['ana']},sistema") == 1
    assert await total(sem_ator=[cena["ana"], cena["bia"], "sistema"]) == 0

    tarefas = _id(d["locais"], "Cadastros › Usuários › Tarefas")
    assert await total(sem_tela=tarefas) == 3  # a gravada como "Tarefas" também sai
    assert await total(sem_tela="Cadastros › Usuários › Tarefas") == 3  # pelo nome também
    assert await total(sem_tela="em_branco") == 4
    assert await total(sem_tela=f"em_branco,{tarefas}") == 2

    assert await total(sem_acao=_id(d["acoes"], "arquivou tarefas")) == 3
    assert await total(sem_acao=_id(d["acoes"], "alterou bancos")) == 4
    assert await total(sem_acao="mandou puxar o estoque (Sincronizações)") == 4
    todas = ",".join(a["id"] for a in d["acoes"])
    assert await total(sem_acao=todas) == 0
    # o que não existe mais é ignorado
    assert await total(sem_ator="x", sem_tela="abc123", sem_acao=["", ",", "abc123"]) == 5
    # junto com os outros filtros
    assert await total(sem_ator="sistema", tela="Cadastros › Banco") == 1
    assert await total(sem_ator="sistema", tipo="acao") == 2


@pytest.mark.asyncio
async def test_a_busca_acha_o_que_a_tela_mostra(client, cena):
    async def acha(busca: str) -> list[str]:
        return _textos(await _ler(client, busca=busca))

    assert len(await acha("integrações › sinc")) == 1  # o Local de hoje
    assert await acha("(sincronizações)") == ["mandou puxar o estoque (Sincronizações)"]
    assert await acha("alterou banc") == ["alterou bancos · Itaú · +1 alteração"]
    assert len(await acha("com erro")) == 1
    assert len(await acha("bia")) == 1
    assert await acha("do Bling") == []  # a frase de antes não aparece na tela
    assert await acha("100%") == []


@pytest.mark.asyncio
async def test_a_frase_de_quem_foi_excluido_vale_inteira(client, db, cena):
    """Só a frase do Sistema perde o que vem entre parênteses. O evento de uma pessoa excluída também
    fica sem `ator_id`: desmarcar a ação dela no filtro tem de tirar a linha."""
    frase = "mandou puxar o estoque (Sincronizações)"
    _evento(db, _brt("2026-08-12", "09:00:00"), acao=frase, ator_nome="x@antigo.com", via="tela")
    await db.commit()
    nomes = [o["nome"] for o in (await _ler(client))["acoes"]]
    assert nomes.count(frase) == 1 and "mandou puxar o estoque" not in nomes
    antes = (await _ler(client))["total"]
    depois = await _ler(client, sem_acao=_id((await _ler(client))["acoes"], frase))
    assert depois["total"] == antes - 2 and frase not in _textos(depois)


@pytest.mark.asyncio
async def test_quem_foi_excluido_tem_opcao_pelo_nome_e_nao_vira_sistema(client, db, cena):
    """M-976 (a lixeira apaga; revisão da junção): o evento de quem saiu do cadastro fica sem
    `ator_id` e com o nome. No "Quem" ele tem a opção dele (pelo nome) e não entra no "Sistema":
    desmarcar o Sistema não esconde o que ele fez, e dá para filtrar só ele."""
    for hora in ("09:00:00", "09:10:00"):
        _evento(db, _brt("2026-08-12", hora), acao="excluiu bancos", ator_nome="Carla Saiu",
                via="tela", tela="Cadastros › Banco")
    await db.commit()
    d = await _ler(client)
    carla = {"id": "nome:" + lista.codigo("Carla Saiu"), "nome": "Carla Saiu"}
    assert d["atores"] == [
        {"id": cena["ana"], "nome": "Ana"},
        {"id": cena["bia"], "nome": "Bia"},
        carla,
        {"id": "sistema", "nome": "Sistema"},
    ]
    assert [p["nome"] for p in d["pessoas"]] == ["Ana", "Bia"], "o filtro de antes é pelo id"

    async def total(**sem) -> int:
        return (await _ler(client, **sem))["total"]

    assert d["total"] == 7
    assert await total(sem_ator="sistema") == 5, "o Sistema sai; a Carla fica"
    assert await total(sem_ator=carla["id"]) == 5
    assert await total(sem_ator=f"{carla['id']},sistema") == 3
    assert await total(sem_ator=[cena["ana"], cena["bia"], "sistema"]) == 2
    assert await total(sem_ator=[cena["ana"], cena["bia"], "sistema", carla["id"]]) == 0


@pytest.mark.asyncio
async def test_evento_sem_frase_e_sem_mudanca_e_acao(client, db, cena):
    _evento(db, _brt("2026-08-12", "07:00:00"), tela="Chamados")
    await db.commit()
    d = await _ler(client)
    assert "ação" in _textos(d)
    assert (await _ler(client, sem_acao=_id(d["acoes"], "ação")))["total"] == 5


# --- Excel ------------------------------------------------------------------------


async def _planilha(client, **params) -> list[tuple]:
    r = await client.get("/api/historico/excel", params=AGOSTO | params)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == excel.TIPO
    livro = load_workbook(io.BytesIO(r.content))
    return [tuple(c.value for c in linha) for linha in livro["Histórico"].iter_rows()]


@pytest.mark.asyncio
async def test_excel_do_periodo_inteiro_igual_a_tela(client, cena, monkeypatch):
    monkeypatch.setattr(excel, "LOTE", 2)  # passa pelos lotes
    r = await client.get("/api/historico/excel", params=AGOSTO)
    assert 'filename="historico_2026-08-10_a_2026-08-12.xlsx"' in r.headers["content-disposition"]
    titulos, *linhas = await _planilha(client)
    assert titulos == ("Nome", "Local", "Ação", "Horário")
    tela = await _ler(client)
    assert [x[2] for x in linhas] == _textos(tela)
    assert [x[0] for x in linhas] == [i["ator"] for i in tela["items"]]
    assert [x[1] for x in linhas] == [i["tela"] for i in tela["items"]]
    assert linhas[0][3] == datetime(2026, 8, 12, 23, 59, 59)  # Brasília
    assert linhas[3][3] == datetime(2026, 8, 11, 9, 30, 15)
    folha = load_workbook(io.BytesIO(r.content))["Histórico"]
    assert folha["D2"].number_format.replace("\\", "") == "dd/mm/yyyy hh:mm:ss"


@pytest.mark.asyncio
async def test_excel_com_as_colunas_os_filtros_e_a_busca_da_tela(client, cena):
    assert (await _planilha(client, colunas="horario,nome", sem_ator="sistema"))[:2] == [
        ("Horário", "Nome"),
        (datetime(2026, 8, 11, 10, 0), "Ana"),
    ]
    assert await _planilha(client, colunas="acao", busca="kia") == [
        ("Ação",),
        ("enviou preço ao marketplace · dg053 · ML kia · terminou com erro",),
    ]
    assert (await _planilha(client, colunas="qualquer"))[0] == ("Nome", "Local", "Ação", "Horário")
    assert await _planilha(client, busca="nada-disso") == [("Nome", "Local", "Ação", "Horário")]


@pytest.mark.asyncio
async def test_excel_texto_que_o_xml_nao_aceita_e_formula(client, db, cena):
    """Sinal de controle quebraria o arquivo; "=1+1" tem de sair como texto."""
    quando = _brt("2026-08-12", "07:00:00")
    _evento(db, quando, acao="=1+1 <b>&\"'\x0b\x1f😀", tela="Chamados")
    await db.commit()
    linhas = await _planilha(client, tela="Chamados", colunas="acao")
    assert linhas[1:] == [("=1+1 <b>&\"'😀",)]
    r = await client.get("/api/historico/excel", params=AGOSTO | {"tela": "Chamados"})
    assert load_workbook(io.BytesIO(r.content))["Histórico"]["C2"].data_type != "f"


@pytest.mark.asyncio
async def test_excel_item_nao_congelado_sai_com_o_nome(client, db, cena):
    """A alteração antiga sem `item`: a tela resolve o nome na hora, e o Excel também."""
    req = uuid.uuid4()
    db.add(HistoricoEvento(
        req_id=req, criado_em=_brt("2026-08-12", "07:00:00"), ator_nome="Sistema", via="sistema",
        metodo="POST", rota="/x", caminho="/x", status=200, n_alteracoes=3, tela="Chamados",
    ))
    db.add(HistoricoAlteracao(
        req_id=req, tabela="historico_acesso", operacao="I", ident={"user_id": cena["bia"]},
    ))
    await db.commit()
    [_, (texto,)] = await _planilha(client, tela="Chamados", colunas="acao")
    assert texto == _textos(await _ler(client, tela="Chamados"))[0]
    assert "Bia" in texto and texto.endswith("+2 alterações")


@pytest.mark.asyncio
async def test_excel_grande_demais(client, cena, monkeypatch):
    monkeypatch.setattr(excel, "MAIS_LINHAS", 4)
    r = await client.get("/api/historico/excel", params=AGOSTO)
    assert (r.status_code, r.json()["detail"]) == (400, "Período grande demais.")
    monkeypatch.setattr(excel, "MAIS_LINHAS", 5)
    assert len(await _planilha(client)) == 6


@pytest.mark.asyncio
async def test_senha_nunca_sai_no_excel_e_baixar_nao_grava_nada(client, db, make_user):
    eu = await make_user(role=UserRole.ADMIN, permissions=VE)
    _logar(client, eu)
    conta = {"platform": "shopee", "account_name": "loja1", "password": "Segredo-99"}
    r = await client.post("/api/pricing/store-info", json=conta)
    assert r.status_code < 400, r.text
    mudou = {"password": "Outra-77", "observation": "senha do aparelho: 4821"}
    r = await client.patch(f"/api/pricing/store-info/{r.json()['id']}", json=mudou)
    assert r.status_code < 400, r.text
    hoje = datetime.now(BRT).date().isoformat()
    tela = (await client.get("/api/historico")).json()
    assert tela["total"] == 2
    for _ in range(2):
        r = await client.get("/api/historico/excel", params={"de": hoje, "ate": hoje})
        linhas = list(load_workbook(io.BytesIO(r.content))["Histórico"].iter_rows(values_only=True))
        assert len(linhas) == tela["total"] + 1
        assert "loja1" in str(linhas)
        assert not [s for s in ("Segredo-99", "Outra-77", "4821") if s in str(linhas)]


# --- o Local gravado -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_o_cabecalho_da_tela_vira_o_local(client, db, make_user):
    eu = await make_user(role=UserRole.ADMIN, permissions=VE)
    _logar(client, eu)

    async def local(i: int, **headers) -> str | None:
        conta = {"platform": "shopee", "account_name": f"loja{i}"}
        r = await client.post("/api/pricing/store-info", json=conta, headers=headers)
        assert r.status_code < 400, r.text
        return (await client.get("/api/historico", params={"limit": 1})).json()["items"][0]["tela"]

    cab, ref = "X-DaVinci-Local", "https://app.hadken.com/alertas"
    assert await local(1) == "Cadastros › Contas"
    assert await local(2, referer=ref) == "Cadastros › Integrações › Alertas"
    mov = quote("Estoque › Movimentação")
    assert await local(3, referer=ref, **{cab: mov}) == "Estoque › Movimentação"
    assert await local(4, referer=ref, **{cab: "inventado"}) == "Cadastros › Integrações › Alertas"
