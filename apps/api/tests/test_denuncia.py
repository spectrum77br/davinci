"""Denúncia: o Mac mini manda a cópia (sync) e as três telas leem."""

import hashlib
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from app.config import get_settings
from app.models import DenunciaRemetente, UserRole

TOKEN = "dnc_teste_" + uuid.uuid4().hex
H = {"Authorization": f"Bearer {TOKEN}"}

_TABELAS = (
    "denuncia_anuncios", "denuncia_lojas", "denuncia_denuncias", "denuncia_casos",
    "denuncia_compras", "denuncia_provas", "denuncia_verificacoes", "denuncia_remetentes",
    "denuncia_robo_status", "denuncia_robo_comandos", "denuncia_robo_tratadas", "denuncia_anexos",
    "denuncia_casos_extra", "denuncia_robo_agenda", "denuncia_relatorios", "denuncia_robo_config",
)


@pytest_asyncio.fixture(autouse=True)
async def _limpa(db):
    for t in _TABELAS:
        await db.execute(text(f"DELETE FROM {t}"))  # noqa: S608
    db.add(DenunciaRemetente(nome="mini teste", token_hash=hashlib.sha256(TOKEN.encode()).hexdigest()))
    await db.commit()
    yield
    for t in _TABELAS:
        await db.execute(text(f"DELETE FROM {t}"))  # noqa: S608
    await db.commit()


@pytest.fixture
def pasta_uploads(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    return tmp_path


def _anuncio(aid, **kw):
    base = {
        "id": aid, "marketplace": "Shopee", "shop_id": "111", "loja": "loja_x",
        "titulo": "Celular X", "url": f"https://shopee.com.br/p/{aid}", "hom": "09604-24-17288",
        "vendas": 10, "grupo": "GRUPO 1", "escopo": "celular", "situacao": "ativo",
        "propria": 0, "visto_primeiro": "2026-09-10 00:00:00", "teste": 0,
    }
    base.update(kw)
    return base


async def _carga(client):
    r = await client.post(
        "/api/denuncia/sync/anuncios",
        json={"linhas": [
            _anuncio("A1", vendas=50),
            _anuncio("A2", vendas=5, situacao="fora do ar"),
            _anuncio("A3", grupo="DESCARTADO"),
            _anuncio("A4", propria=1),
        ]},
        headers=H,
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        "/api/denuncia/sync/denuncias",
        json={"linhas": [
            {"id": 1, "anuncio_id": "A1", "canal": "Shopee", "protocolo": "P1", "data": "2026-09-20",
             "situacao": "Enviada", "tipo": "normal", "texto": "denúncia"},
            {"id": 2, "anuncio_id": "A2", "canal": "Shopee", "protocolo": "P1", "data": "2026-09-20",
             "situacao": "Enviada", "tipo": "normal"},
            {"id": 3, "anuncio_id": "A1", "canal": "Anatel SEI", "protocolo": None, "data": "2026-09-25",
             "situacao": "Pendente", "tipo": "reiteração"},
        ]},
        headers=H,
    )
    assert r.status_code == 200, r.text
    await client.post(
        "/api/denuncia/sync/casos",
        json={"linhas": [{"id": 7, "codigo": "CASO-001", "anuncio_id": "A1", "titulo": "Caso 1",
                          "status": "Com jurídico", "aberto_em": "2026-09-15"}]},
        headers=H,
    )
    await client.post(
        "/api/denuncia/sync/compras",
        json={"linhas": [{"id": 3, "anuncio_id": "A1", "caso_id": 7, "status": "Recebido", "valor_pago": 99.9}]},
        headers=H,
    )


async def test_sync_exige_token(client):
    r = await client.post("/api/denuncia/sync/anuncios", json={"linhas": []})
    assert r.status_code == 401
    r = await client.post(
        "/api/denuncia/sync/anuncios", json={"linhas": []}, headers={"Authorization": "Bearer errado"}
    )
    assert r.status_code == 401


async def test_sync_revogado_nao_entra(client, db):
    await db.execute(text("UPDATE denuncia_remetentes SET revoked_at = now()"))
    await db.commit()
    r = await client.post("/api/denuncia/sync/anuncios", json={"linhas": []}, headers=H)
    assert r.status_code == 401


async def test_sync_tabela_desconhecida(client):
    r = await client.post("/api/denuncia/sync/usuarios", json={"linhas": []}, headers=H)
    assert r.status_code == 404


async def test_sync_regrava_e_remove(client, db):
    await _carga(client)
    r = await client.post(
        "/api/denuncia/sync/anuncios", json={"linhas": [_anuncio("A1", vendas=77)]}, headers=H
    )
    assert r.json() == {"gravadas": 1, "apagadas": 0}
    vendas = (await db.execute(text("SELECT vendas, dados->>'vendas' FROM denuncia_anuncios WHERE id='A1'"))).one()
    assert vendas == (77, "77")
    r = await client.post("/api/denuncia/sync/anuncios", json={"removidos": ["A2"]}, headers=H)
    assert r.json()["apagadas"] == 1
    ultimo = (await db.execute(text("SELECT ultimo_envio_em FROM denuncia_remetentes"))).scalar()
    assert ultimo is not None


async def test_tela_anuncios_esconde_descartado_e_propria(client, make_user, auth_as):
    await _carga(client)
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    r = await client.get("/api/denuncia/anuncios")
    assert r.status_code == 200, r.text
    j = r.json()
    assert [i["id"] for i in j["itens"]] == ["A1", "A2"]  # vendas desc; A3 descartado, A4 própria
    a1 = j["itens"][0]
    assert a1["nden"] == 2 and a1["caso"] == "CASO-001" and a1["hom"] == "09604-24-17288"
    assert j["numeros"] == {"total": 2, "ativos": 1, "fora_do_ar": 1, "com_denuncia": 2}
    r = await client.get("/api/denuncia/anuncios", params={"grupo": "DESCARTADO"})
    assert [i["id"] for i in r.json()["itens"]] == ["A3"]
    r = await client.get("/api/denuncia/anuncios", params={"q": "17288", "situacao": "ativo"})
    assert [i["id"] for i in r.json()["itens"]] == ["A1"]


async def test_tela_sem_permissao(client, make_user, auth_as):
    auth_as(await make_user(permissions={}))
    r = await client.get("/api/denuncia/anuncios")
    assert r.status_code == 403


async def test_tela_denuncias_junta_protocolo(client, make_user, auth_as):
    await _carga(client)
    auth_as(await make_user(role=UserRole.ADMIN))
    j = (await client.get("/api/denuncia/denuncias")).json()
    assert j["total"] == 2
    shopee = next(g for g in j["itens"] if g["protocolo"] == "P1")
    assert sorted(shopee["ids"]) == [1, 2]
    assert {a["id"] for a in shopee["anuncios"]} == {"A1", "A2"}
    assert j["resumo"]["Shopee"] == {"total": 1, "Enviada": 1}
    j = (await client.get("/api/denuncia/denuncias", params={"canal": "Anatel SEI"})).json()
    assert [g["id"] for g in j["itens"]] == [3]
    d = (await client.get("/api/denuncia/denuncias/2")).json()
    assert {x["id"] for x in d["linhas"]} == {1, 2}


async def test_tela_casos(client, make_user, auth_as):
    await _carga(client)
    auth_as(await make_user(role=UserRole.ADMIN))
    j = (await client.get("/api/denuncia/casos")).json()
    assert j["itens"][0]["codigo"] == "CASO-001"
    assert j["itens"][0]["compra"]["status"] == "Recebido" and j["itens"][0]["loja"] == "loja_x"
    # status pelos fatos (01/10): não enviado ao advogado + compra recebida = "Produto recebido"
    assert j["itens"][0]["status"] == "Produto recebido" and j["itens"][0]["status_mini"] == "Com jurídico"
    # lista de compra (01/10): link do anúncio e a compra do caso vão juntos
    assert j["itens"][0]["url"] == "https://shopee.com.br/p/A1"
    assert j["itens"][0]["compra"]["valor_pago"] == 99.9
    assert (j["itens"][0]["grupo"], j["itens"][0]["nosso"], j["itens"][0]["diversos"]) == ("GRUPO 1", 1, 0)
    c = (await client.get("/api/denuncia/casos/7")).json()
    assert c["compras"][0]["valor_pago"] == 99.9
    assert {d["id"] for d in c["denuncias"]} == {1, 3}


async def test_prova_arquivo_sobe_e_confere_hash(client, make_user, auth_as, pasta_uploads):
    conteudo = b"\x89PNG fake"
    sha = hashlib.sha256(conteudo).hexdigest()
    r = await client.post(
        "/api/denuncia/sync/provas",
        json={"linhas": [
            {"id": 10, "anuncio_id": "A1", "tipo": "Captura no ato", "arquivo": "A1/x.png",
             "nome_original": "x.png", "sha256": sha, "tamanho": len(conteudo),
             "mega_caminho": "/Fiscalização/Denuncias/A1 - loja_x/x.png", "mega_em": "2026-09-30 00:11:33"},
            {"id": 11, "anuncio_id": "A1", "tipo": "Outro", "arquivo": "A1/y.pdf", "sha256": "0" * 64},
        ]},
        headers=H,
    )
    assert r.status_code == 200
    faltam = (await client.get("/api/denuncia/sync/provas-sem-arquivo", headers=H)).json()["ids"]
    assert faltam == [11, 10]
    r = await client.put("/api/denuncia/sync/provas/11/arquivo", content=conteudo, headers=H)
    assert r.status_code == 409  # hash diferente: nada guardado
    r = await client.put("/api/denuncia/sync/provas/10/arquivo", content=conteudo, headers=H)
    assert r.status_code == 200, r.text
    assert (pasta_uploads / "denuncia/provas/10.png").read_bytes() == conteudo
    assert (await client.get("/api/denuncia/sync/provas-sem-arquivo", headers=H)).json()["ids"] == [11]
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.get("/api/denuncia/provas/10/arquivo")
    assert r.status_code == 200 and r.content == conteudo
    assert r.headers["content-type"] == "image/png"
    assert (await client.get("/api/denuncia/provas/11/arquivo")).status_code == 404
    # sumiu no mini → some a linha e o arquivo
    await client.post("/api/denuncia/sync/provas", json={"removidos": [10]}, headers=H)
    assert not (pasta_uploads / "denuncia/provas/10.png").exists()


async def test_prova_html_sempre_baixa_com_sandbox(client, make_user, auth_as, pasta_uploads):
    """Página salva do marketplace nunca abre na origem do DaVinci."""
    html = b"<html><script>alert(1)</script></html>"
    await client.post(
        "/api/denuncia/sync/provas",
        json={"linhas": [{"id": 20, "anuncio_id": "A1", "tipo": "Dossiê", "arquivo": "A1/pagina.html",
                          "sha256": hashlib.sha256(html).hexdigest()}]},
        headers=H,
    )
    assert (await client.put("/api/denuncia/sync/provas/20/arquivo", content=html, headers=H)).status_code == 200
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.get("/api/denuncia/provas/20/arquivo")
    assert r.status_code == 200
    assert r.headers["content-disposition"].startswith("attachment")
    assert r.headers["content-security-policy"] == "sandbox"
    assert r.headers["x-content-type-options"] == "nosniff"


async def test_resumo_conta_provas_fora_do_mega_e_ficha_traz_caminho(client, make_user, auth_as):
    await _carga(client)
    await client.post(
        "/api/denuncia/sync/provas",
        json={"linhas": [
            {"id": 30, "anuncio_id": "A1", "tipo": "Print", "arquivo": "A1/a.png",
             "mega_caminho": "/Fiscalização/Denuncias/A1 - loja_x/a.png", "mega_em": "2026-09-30 00:11:33"},
            {"id": 31, "anuncio_id": "A1", "tipo": "Print", "arquivo": "A1/b.png", "mega_caminho": None, "mega_em": None},
        ]},
        headers=H,
    )
    auth_as(await make_user(role=UserRole.ADMIN))
    r = (await client.get("/api/denuncia/resumo")).json()
    assert r["provas"] == 2 and r["provas_fora_do_mega"] == 1
    ficha = (await client.get("/api/denuncia/anuncios/A1")).json()
    caminhos = {p["id"]: p["mega_caminho"] for p in ficha["provas"]}
    assert caminhos == {30: "/Fiscalização/Denuncias/A1 - loja_x/a.png", 31: None}


async def test_ficha_agrupa_provas_atual_denuncias_historico(client, make_user, auth_as):
    """28/10: a tela mostra só o que vale; prints antigos e inválidos vão pro histórico (nada é apagado)."""
    await _carga(client)

    def prova(pid, tipo, nome, em, obs=""):
        return {"id": pid, "anuncio_id": "A1", "tipo": tipo, "nome_original": nome, "arquivo": f"A1/{nome}",
                "enviado_em": em, "obs": obs}

    await client.post(
        "/api/denuncia/sync/provas",
        json={"linhas": [
            prova(40, "Captura no ato", "A1_20261001_100000.png", "2026-10-01 10:00:00"),
            prova(41, "Captura no ato", "A1_20261001_100000.html", "2026-10-01 10:00:01"),
            prova(42, "Captura no ato", "A1_20261020_100000.png", "2026-10-20 10:00:00"),
            prova(43, "Captura no ato", "A1_20261020_100000.html", "2026-10-20 10:00:01"),
            prova(44, "Captura inválida (tela de verificação)", "A1_20261025_100000.png", "2026-10-25 10:00:00"),
            prova(45, "Captura no ato", "1_captura_A1.pdf", "2026-10-26 10:00:00",
                  "Captura enviada à Anatel (SEI) — processo 53500.1"),
            prova(46, "Registro da denúncia", "A1_modal.png", "2026-09-20 10:00:00"),
            prova(47, "Foto", "foto.jpg", "2026-10-22 10:00:00"),
        ]},
        headers=H,
    )
    auth_as(await make_user(role=UserRole.ADMIN))
    ficha = (await client.get("/api/denuncia/anuncios/A1")).json()
    grupos = {p["id"]: p["grupo"] for p in ficha["provas"]}
    assert grupos == {
        40: "historico", 41: "historico",   # print antigo: já há um mais novo
        42: "atual", 43: "atual",           # o último print (imagem + cópia da página)
        44: "historico",                    # inválido, mesmo sendo o mais novo
        45: "atual",                        # a cópia que foi à Anatel não conta como print
        46: "denuncias",
        47: "atual",
    }


async def test_pulso_marca_contato_sem_mandar_nada(client, db):
    assert (await db.execute(text("SELECT ultimo_envio_em FROM denuncia_remetentes"))).scalar() is None
    r = await client.post("/api/denuncia/sync/pulso", headers=H)
    assert r.status_code == 200
    db.expire_all()
    assert (await db.execute(text("SELECT ultimo_envio_em FROM denuncia_remetentes"))).scalar() is not None
    assert (await client.post("/api/denuncia/sync/pulso")).status_code == 401


# ───────────────────────────────── aba Robô (01/10/2026)


def _tarefa(acao, janela, status, **kw):
    pedido = kw.pop("pedido_em", f"{janela[:10]}T{janela[11:13]}:00:00-03:00")
    return {
        # no mini a chave é o nome do gatilho: a retomada (_r1220) tem outra
        "chave": f"tarefa_{acao}_{janela}_r{pedido[11:13]}{pedido[14:16]}",
        "estado": "erro" if status == "erro" else "ok", "detalhe": "", "o_que_fazer": "",
        "dados": {"acao": acao, "nome": acao, "janela": janela, "status": status,
                  "pedido_em": pedido, **kw},
    }


def _resumo(*tarefas, **itens):
    base = [
        {"chave": "agente", "estado": "ok", "detalhe": "v20 no ar", "o_que_fazer": "",
         "dados": {"versao": "20", "desde": "2026-10-01T10:13:56-03:00"}},
        {"chave": "fila_M", "estado": "ok", "detalhe": "rodando: Mercado Livre", "o_que_fazer": "",
         "dados": {"rodando": {"acao": "procura", "nome": "procurar anúncios novos",
                               "desde": "2026-10-01T12:07:00-03:00",
                               "progresso": "Shopee pág 3 de 17"},
                   "proximos": [{"acao": "denuncias", "nome": "denúncias"}], "n_proximos": 1}},
        *({"chave": f"fila_{f}", "estado": "ok", "detalhe": "livre", "o_que_fazer": "",
           "dados": {"rodando": None}} for f in ("S", "E")),
        *tarefas,
    ]
    for k, v in itens.items():
        base.append({"chave": k, **v})
    return {"quando": "2026-10-01T12:30:00-03:00", "itens": base}


def test_painel_frentes_agenda_e_alarme():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.services.denuncia_robo import montar_painel

    br = ZoneInfo("America/Sao_Paulo")
    agora = datetime(2026, 10, 1, 12, 30, tzinfo=br)
    j = "2026-10-01_12h"
    resumo = _resumo(
        _tarefa("checagem", j, "concluida", pedido_em="2026-10-01T11:45:00-03:00"),
        _tarefa("procura", j, "rodando", progresso="Shopee pág 3 de 17"),
        _tarefa("denuncias", j, "erro", pedido_em="2026-10-01T12:00:00-03:00",
                erro="captcha"),
        _tarefa("denuncias", j, "fila", pedido_em="2026-10-01T12:20:00-03:00"),
        sei_assinatura={"estado": "atencao", "detalhe": "loja X aguardando assinatura desde 12:10",
                        "o_que_fazer": "Assinar no Safari", "dados": {}},
        problemas={"estado": "erro", "detalhe": "", "o_que_fazer": "", "dados": {"lista": [
            {"quando": "2026-10-01 12:05", "tarefa": "código do sei", "problema": "não chegou",
             "pergunta": "encaminhar o e-mail", "bloqueia": True},
            {"quando": "2026-10-01 11:00", "tarefa": "ML 429", "problema": "limite",
             "pergunta": "nada", "bloqueia": False},
        ]}},
    )
    resumo["itens"].append(_tarefa("ciclo_emails", "2026-10-01_06h", "concluida"))
    # 02/10: agenda por passo (a tabela do DaVinci) — some o horário fixo 06/12/18h
    agenda = {
        "checagem": {"ligado": True, "horarios": ["11:45"]},
        "procura": {"ligado": True, "horarios": ["06:00", "12:00"]},
        "anatel": {"ligado": True, "horarios": ["12:00"]},
        "compras": {"ligado": False, "horarios": ["06:00"]},   # desligado: não é alarme
        "ativos_inativos": {"ligado": True, "horarios": ["12:15"]},   # ainda nos 20 min de folga
        # 13/10: o Jurídico saiu da lista (virou botão na ficha do caso) — agenda velha não alarma
        "juridico": {"ligado": True, "horarios": ["06:00"]},
    }
    p = montar_painel(resumo, agora, agora, agenda=agenda)

    assert p["conectado"] is True and p["agente"]["versao"] == "20"
    assert "rodadas" not in p

    m = next(f for f in p["frentes"] if f["fila"] == "M")
    assert m["fazendo"] == "Procurar anúncios novos" and m["progresso"] == "Shopee pág 3 de 17"
    assert m["proximos"] == ["Denúncias Nossos"]

    # aba Passos (02/10): 0 a 9, com a última vez de hoje; os antigos não têm botão
    passos = {x["acao"]: x for x in p["passos"]}
    # 05/10: sem Compras e sem Perguntas; Jurídico no fim e os números em sequência
    # 05/10: + Réplica no 6 e Tempo parado no 8
    # 13/10: o Jurídico (9) saiu — virou botão na ficha do caso; o Ativos/inativos fica no fim
    assert [x["ordem"] for x in p["passos"]] == list(range(9))
    assert p["passos"][0]["acao"] == "checagem" and p["passos"][-1]["acao"] == "ativos_inativos"
    assert "juridico" not in passos
    # 05/11: o print vem antes da denúncia — 3 Prints pendentes, 4 Nossos, 5 Diversos, 6 Anatel, 7 Réplica, 8 Ativos
    assert [x["acao"] for x in p["passos"][5:9]] == [
        "diversos", "anatel", "replica_diversos", "ativos_inativos"]
    assert "capa_perguntas" not in [x["acao"] for x in p["passos"]]
    assert "aproveitar_parado" not in passos
    assert [x["acao"] for x in p["passos"][2:5]] == ["procura", "prints", "denuncias"]
    assert passos["prints"]["nome"] == "Prints pendentes"
    assert not any(x["em_criacao"] for x in p["passos"])
    assert passos["anatel"]["em_criacao"] is False and passos["anatel"]["explicacao"]["passos"]
    assert any("148" in q for q in passos["prints"]["explicacao"]["quem"])
    assert "varredura_mercadolivre" not in passos and "conferencia" not in passos
    assert passos["procura"]["ultima"]["status"] == "rodando"
    assert passos["denuncias"]["ultima"]["vezes"] == 2
    assert "compras" not in passos and passos["ativos_inativos"]["ultima"] is None
    assert passos["procura"]["agenda"] == {"ligado": True, "horarios": ["06:00", "12:00"], "no_robo": None,
                                           "fora_da_janela": []}
    assert passos["denuncias"]["agenda"] == {"ligado": False, "horarios": [], "no_robo": None,
                                             "fora_da_janela": []}

    pessoa = [x["titulo"] for x in p["ocorrencias"] if x["tipo"] == "pessoa"]
    assert "SEI esperando a assinatura da titular" in pessoa
    assert "código do sei" in pessoa
    # procura das 06:00 nunca pedida e anatel das 12:00 sem tarefa: alarme; o das 12:00 da
    # procura rodou, a checagem foi pedida, compras está desligado, o ativos/inativos ainda tem
    # folga e o jurídico não é mais passo
    nao = sorted(x["titulo"] for x in p["ocorrencias"] if "não começou" in x["titulo"])
    assert nao == ["2 · Procurar anúncios novos das 06:00 não começou",
                   "6 · Denúncias Anatel das 12:00 não começou"]
    assert [x["titulo"] for x in p["ocorrencias"] if x["tipo"] == "aviso"] == ["ML 429"]
    # "Tratado" tira da lista (só a marcada)
    sei_cod = next(x for x in p["ocorrencias"] if x["titulo"] == "código do sei")
    assert sei_cod["origem"] == "robo" and sei_cod["chave"].startswith("prob:")
    p2 = montar_painel(resumo, agora, agora, tratadas={sei_cod["chave"]}, agenda=agenda)
    assert "código do sei" not in [x["titulo"] for x in p2["ocorrencias"]]
    assert len(p2["ocorrencias"]) == len(p["ocorrencias"]) - 1


def test_painel_mini_sem_noticia_e_nunca():
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from app.services.denuncia_robo import montar_painel

    agora = datetime(2026, 10, 1, 9, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
    p = montar_painel(_resumo(), agora - timedelta(minutes=12), agora)
    assert p["conectado"] is False
    assert p["ocorrencias"][0]["titulo"] == "O Mac mini não dá notícia há 12 min"
    p = montar_painel(None, None, agora, agenda={"procura": {"ligado": True, "horarios": ["06:00"]}})
    assert p["ocorrencias"][0]["titulo"] == "O Mac mini nunca mandou o estado do robô"
    # sem notícia do mini o alarme é o de cima, não "não começou"
    assert not any("não começou" in x["titulo"] for x in p["ocorrencias"])


async def test_robo_sync_e_tela(client, make_user, auth_as):
    assert (await client.post("/api/denuncia/sync/robo", json=_resumo())).status_code == 401
    r = await client.post("/api/denuncia/sync/robo", json={"itens": "x"}, headers=H)
    assert r.status_code == 422
    r = await client.post("/api/denuncia/sync/robo", json=_resumo(), headers=H)
    assert r.status_code == 200, r.text
    # o segundo resumo substitui o primeiro (uma linha por remetente)
    r = await client.post("/api/denuncia/sync/robo",
                          json=_resumo(agente={"estado": "erro", "detalhe": "agente parado",
                                               "o_que_fazer": "Abrir o 6", "dados": {}}),
                          headers=H)
    assert r.status_code == 200, r.text

    auth_as(await make_user(permissions={}))
    assert (await client.get("/api/denuncia/robo")).status_code == 403
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    j = (await client.get("/api/denuncia/robo")).json()
    assert j["conectado"] is True
    assert "rodadas" not in j and len(j["frentes"]) == 3
    assert any(x["titulo"] == "Robô parado" for x in j["ocorrencias"])


# ───────────────────────────────── provas sob demanda (01/10/2026)


async def _prova(client, pid, conteudo, nome="x.png"):
    r = await client.post(
        "/api/denuncia/sync/provas",
        json={"linhas": [{"id": pid, "anuncio_id": "A1", "tipo": "Captura no ato",
                          "arquivo": f"A1/{nome}", "nome_original": nome, "sha256": hashlib.sha256(conteudo).hexdigest(),
                          "tamanho": len(conteudo)}]},
        headers=H,
    )
    assert r.status_code == 200, r.text


async def test_prova_sob_demanda_pede_ao_mini_e_abre(client, make_user, auth_as, pasta_uploads):
    conteudo = b"\x89PNG prova 20"
    await _prova(client, 20, conteudo)
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    # ninguém pediu ainda: o mini não tem o que mandar
    assert (await client.get("/api/denuncia/sync/provas-pedidas", headers=H)).json()["ids"] == []

    r = await client.post("/api/denuncia/provas/20/preparar")
    assert r.status_code == 200 and r.json()["pronto"] is False
    assert (await client.get("/api/denuncia/sync/provas-pedidas", headers=H)).json()["ids"] == [20]
    assert (await client.get("/api/denuncia/sync/provas-pedidas")).status_code == 401

    r = await client.put("/api/denuncia/sync/provas/20/arquivo", content=conteudo, headers=H)
    assert r.status_code == 200, r.text
    assert (await client.get("/api/denuncia/sync/provas-pedidas", headers=H)).json()["ids"] == []
    assert (await client.post("/api/denuncia/provas/20/preparar")).json() == {"pronto": True}
    r = await client.get("/api/denuncia/provas/20/arquivo")
    assert r.status_code == 200 and r.content == conteudo
    assert (await client.post("/api/denuncia/provas/999/preparar")).status_code == 404


async def test_prova_pedido_velho_caduca(client, db, make_user, auth_as, pasta_uploads):
    await _prova(client, 21, b"x")
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    await client.post("/api/denuncia/provas/21/preparar")
    await db.execute(text(
        "UPDATE denuncia_provas SET arquivo_pedido_em = now() - interval '11 minutes' WHERE id = 21"
    ))
    await db.commit()
    # mini desligado na hora do clique: o pedido não fica pendurado pra sempre
    assert (await client.get("/api/denuncia/sync/provas-pedidas", headers=H)).json()["ids"] == []
    # clicou de novo: pede de novo
    await client.post("/api/denuncia/provas/21/preparar")
    assert (await client.get("/api/denuncia/sync/provas-pedidas", headers=H)).json()["ids"] == [21]


async def test_prova_teto_apaga_a_aberta_ha_mais_tempo(
    client, db, make_user, auth_as, pasta_uploads, monkeypatch
):
    import os

    from app.routers import denuncia as rota

    monkeypatch.setattr(rota, "TETO_PROVAS_BYTES", 25)
    a, b = b"a" * 15, b"b" * 15
    await _prova(client, 30, a)
    await _prova(client, 31, b)
    r = await client.put("/api/denuncia/sync/provas/30/arquivo", content=a, headers=H)
    assert r.status_code == 200
    velho = pasta_uploads / "denuncia/provas/30.png"
    os.utime(velho, (1, 1))
    r = await client.put("/api/denuncia/sync/provas/31/arquivo", content=b, headers=H)
    assert r.status_code == 200
    # 30 + 31 passam de 25 bytes: sai a 30 (a mais antiga), fica a que acabou de chegar
    assert not velho.exists()
    assert (pasta_uploads / "denuncia/provas/31.png").exists()
    db.expire_all()
    locais = dict((await db.execute(text("SELECT id, arquivo_local FROM denuncia_provas"))).all())
    assert locais[30] is None and locais[31]
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    assert (await client.post("/api/denuncia/provas/30/preparar")).json()["pronto"] is False


def test_painel_passos_antigos_ganham_nome():
    """Até 02/10 os passos 2–6 eram por site (e havia o 7, Relatório): sem botão, mas com nome."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.services.denuncia_robo import montar_painel

    agora = datetime(2026, 10, 1, 12, 30, tzinfo=ZoneInfo("America/Sao_Paulo"))
    resumo = _resumo()
    m = next(i for i in resumo["itens"] if i["chave"] == "fila_M")
    m["dados"] = {"rodando": {"acao": "varredura_tiktok", "nome": "varredura tiktok"},
                  "proximos": [{"acao": "relatorio", "nome": "relatorio"}]}
    p = montar_painel(resumo, agora, agora)
    f = next(x for x in p["frentes"] if x["fila"] == "M")
    assert f["fazendo"] == "TikTok (antigo)" and f["proximos"] == ["Relatório (fora da rotina)"]
    assert "relatorio" not in {x["acao"] for x in p["passos"]}


def test_painel_modo_manual_nao_acusa_rodada():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.services.denuncia_robo import montar_painel

    agora = datetime(2026, 10, 1, 19, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
    # o mini manda a agenda que o despertador dele está seguindo
    resumo = dict(_resumo(_tarefa("procura", "2026-10-01_12h", "concluida")),
                  despertador={"ligado": False, "agenda": {
                      "procura": {"ligado": True, "horarios": ["06:00"]}}})
    agenda = {"procura": {"ligado": True, "horarios": ["06:00"]},
              "anatel": {"ligado": True, "horarios": ["06:00"]}}
    p = montar_painel(resumo, agora, agora, agenda=agenda)
    assert p["modo"] == "manual"
    assert not any("não começou" in x["titulo"] for x in p["ocorrencias"])
    passos = {x["acao"]: x for x in p["passos"]}
    assert passos["procura"]["agenda"]["no_robo"] is True     # o robô já segue
    assert passos["anatel"]["agenda"]["no_robo"] is False     # ainda não chegou lá
    assert passos["ativos_inativos"]["agenda"]["no_robo"] is True    # desligado nos dois



async def test_robo_botoes_ligar_e_rodar_passo(client, make_user, auth_as):
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    r = await client.post("/api/denuncia/robo/automatico", json={"ligado": True})
    assert r.status_code == 403  # só quem edita a Denúncia aperta os botões

    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    r = await client.post("/api/denuncia/robo/automatico", json={"ligado": "sim"})
    assert r.status_code == 422
    r = await client.post("/api/denuncia/robo/passo", json={"acao": "rm -rf"})
    assert r.status_code == 422
    r = await client.post("/api/denuncia/robo/automatico", json={"ligado": False})
    assert r.status_code == 200
    r = await client.post("/api/denuncia/robo/passo", json={"acao": "varredura_mercadolivre"})
    assert r.status_code == 422  # passo antigo (até 02/10) não tem mais botão
    # 13/10: o Jurídico saiu da lista (virou botão na ficha do caso): nem rodar, nem agenda; Tempo parado saiu
    for acao in ("juridico",):
        r = await client.post("/api/denuncia/robo/passo", json={"acao": acao})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "denuncia_robo_passo_invalido"
        r = await client.put(f"/api/denuncia/robo/agenda/{acao}", json={"ligado": True})
        assert r.status_code == 422
    r = await client.post("/api/denuncia/robo/passo", json={"acao": "aproveitar_parado"})
    assert r.status_code == 422
    r = await client.post("/api/denuncia/robo/passo", json={"acao": "procura"})
    assert r.status_code == 200, r.text

    # o mini busca os pendentes, executa e responde
    assert (await client.get("/api/denuncia/sync/robo/comandos")).status_code == 401
    cmds = (await client.get("/api/denuncia/sync/robo/comandos", headers=H)).json()["comandos"]
    assert [(c["tipo"], c["dados"]) for c in cmds] == [
        ("automatico", {"ligado": False}), ("passo", {"acao": "procura"})]
    r = await client.post(f"/api/denuncia/sync/robo/comandos/{cmds[0]['id']}",
                          json={"ok": True, "resultado": "rotina automática desligada"}, headers=H)
    assert r.status_code == 200
    resto = (await client.get("/api/denuncia/sync/robo/comandos", headers=H)).json()["comandos"]
    assert [c["id"] for c in resto] == [cmds[1]["id"]]

    j = (await client.get("/api/denuncia/robo")).json()
    assert [c["tipo"] for c in j["comandos"]] == ["passo", "automatico"]
    assert j["comandos"][1]["ok"] is True and j["comandos"][1]["entregue_em"]
    assert len(j["passos"]) == 9  # 13/10: 0 a 8 (o Jurídico virou botão na ficha do caso)


async def test_robo_agenda_salva_e_mini_puxa(client, make_user, auth_as):
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    r = await client.put("/api/denuncia/robo/agenda/procura", json={"ligado": True})
    assert r.status_code == 403

    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    r = await client.put("/api/denuncia/robo/agenda/procura",
                         json={"ligado": True, "horarios": ["06:00", "05:30", "06:00"]})
    assert r.status_code == 200, r.text
    assert r.json() == {"acao": "procura", "ligado": True, "horarios": ["05:30", "06:00"]}
    # só a chave: os horários ficam
    r = await client.put("/api/denuncia/robo/agenda/procura", json={"ligado": False})
    assert r.json()["horarios"] == ["05:30", "06:00"] and r.json()["ligado"] is False
    r = await client.put("/api/denuncia/robo/agenda/ativos_inativos", json={"ligado": True, "horarios": ["23:00"]})
    assert r.status_code == 200
    for corpo, acao in (({"horarios": ["25:00"]}, "procura"), ({"horarios": "06:00"}, "procura"),
                        ({"ligado": "sim"}, "procura"), ({}, "procura"), ({"ligado": True}, "relatorio")):
        assert (await client.put(f"/api/denuncia/robo/agenda/{acao}", json=corpo)).status_code == 422

    # o mini puxa a agenda inteira (e recebe o comando "agenda" pra puxar na hora)
    assert (await client.get("/api/denuncia/sync/robo/agenda")).status_code == 401
    ag = (await client.get("/api/denuncia/sync/robo/agenda", headers=H)).json()["agenda"]
    assert ag == {"procura": {"ligado": False, "horarios": ["05:30", "06:00"]},
                  "ativos_inativos": {"ligado": True, "horarios": ["23:00"]}}
    cmds = (await client.get("/api/denuncia/sync/robo/comandos", headers=H)).json()["comandos"]
    assert [(c["tipo"], c["dados"]["acao"], c["dados"]["ligado"]) for c in cmds] == [
        ("agenda", "procura", True), ("agenda", "procura", False), ("agenda", "ativos_inativos", True)]

    j = (await client.get("/api/denuncia/robo")).json()
    passos = {x["acao"]: x for x in j["passos"]}
    assert passos["ativos_inativos"]["agenda"]["ligado"] is True
    assert passos["procura"]["agenda"]["horarios"] == ["05:30", "06:00"]



def test_janela_noite_regras_e_painel():
    """16/10 (Vinicius: "regra horario inicio e fim"): janela da noite 18:00 → 07:00. Horário da agenda
    fora dela não é pedido pelo robô — não vira "não começou" e a tela marca."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.services.denuncia_robo import dentro_da_janela, montar_painel, normalizar_janela

    j = {"ligado": True, "inicio": "18:00", "fim": "07:00"}
    assert normalizar_janela(j) == j
    for ruim in (None, {}, {"ligado": "sim", "inicio": "18:00", "fim": "07:00"},
                 {"ligado": True, "inicio": "18:00", "fim": "18:00"},
                 {"ligado": True, "inicio": "25:00", "fim": "07:00"}, {"ligado": True, "inicio": "18:00"}):
        assert normalizar_janela(ruim) is None
    # passa da meia-noite: 18:00–23:59 e 00:00–06:59
    assert [h for h in ("17:59", "18:00", "23:30", "00:00", "06:59", "07:00", "12:00")
            if dentro_da_janela(h, j)] == ["18:00", "23:30", "00:00", "06:59"]
    # janela no mesmo dia (08:00 → 12:00)
    assert dentro_da_janela("08:00", {"ligado": True, "inicio": "08:00", "fim": "12:00"})
    assert not dentro_da_janela("12:00", {"ligado": True, "inicio": "08:00", "fim": "12:00"})
    # desligada ou sem janela = sempre dentro
    assert dentro_da_janela("12:00", {**j, "ligado": False}) and dentro_da_janela("12:00", None)

    br = ZoneInfo("America/Sao_Paulo")
    agora = datetime(2026, 10, 16, 13, 0, tzinfo=br)
    agenda = {"procura": {"ligado": True, "horarios": ["12:00", "18:00"]},
              "anatel": {"ligado": True, "horarios": ["12:00"]}}
    resumo = dict(_resumo(), despertador={"ligado": True, "agenda": agenda, "janela_noite": j})
    p = montar_painel(resumo, agora, agora, agenda=agenda, janela=j)
    titulos = [o["titulo"] for o in p["ocorrencias"]]
    assert not any("não começou" in t for t in titulos)   # 12:00 está fora da janela: o robô não pede
    passos = {x["acao"]: x for x in p["passos"]}
    assert passos["procura"]["agenda"]["fora_da_janela"] == ["12:00"]
    assert passos["anatel"]["agenda"]["fora_da_janela"] == ["12:00"]
    assert p["janela"] == {**j, "no_robo": True}

    # sem janela, o mesmo 12:00 é alarme (como antes)
    p = montar_painel(resumo, agora, agora, agenda=agenda, janela={**j, "ligado": False})
    assert any("não começou" in o["titulo"] for o in p["ocorrencias"])
    assert p["janela"]["no_robo"] is False          # o robô ainda segue a ligada
    # agente antigo (não manda janela_noite) = não sabemos
    resumo["despertador"] = {"ligado": True, "agenda": agenda}
    assert montar_painel(resumo, agora, agora, agenda=agenda, janela=j)["janela"]["no_robo"] is None


async def test_robo_janela_salva_e_mini_puxa(client, make_user, auth_as):
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    # sem linha na tabela vale a padrão (18:00 → 07:00, ligada)
    assert (await client.get("/api/denuncia/robo")).json()["janela"] == {
        "ligado": True, "inicio": "18:00", "fim": "07:00", "no_robo": None}
    r = await client.put("/api/denuncia/robo/janela", json={"ligado": True, "inicio": "19:00", "fim": "06:30"})
    assert r.status_code == 403

    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    r = await client.put("/api/denuncia/robo/janela", json={"ligado": True, "inicio": "19:00", "fim": "06:30"})
    assert r.status_code == 200, r.text
    assert r.json() == {"ligado": True, "inicio": "19:00", "fim": "06:30"}
    for corpo in ({"ligado": True, "inicio": "19:00", "fim": "19:00"}, {"ligado": True, "inicio": "7h", "fim": "18:00"},
                  {"inicio": "19:00", "fim": "06:30"}, {}):
        assert (await client.put("/api/denuncia/robo/janela", json=corpo)).status_code == 422
    r = await client.put("/api/denuncia/robo/janela", json={"ligado": False, "inicio": "19:00", "fim": "06:30"})
    assert r.json()["ligado"] is False

    # o mini puxa junto com a agenda e recebe o comando "agenda" pra puxar na hora
    sync = (await client.get("/api/denuncia/sync/robo/agenda", headers=H)).json()
    assert sync["janela_noite"] == {"ligado": False, "inicio": "19:00", "fim": "06:30"}
    cmds = (await client.get("/api/denuncia/sync/robo/comandos", headers=H)).json()["comandos"]
    assert [(c["tipo"], c["dados"]["janela_noite"]["ligado"]) for c in cmds] == [("agenda", True), ("agenda", False)]
    assert (await client.get("/api/denuncia/robo")).json()["janela"]["inicio"] == "19:00"


async def test_robo_tratado_some_e_resolve_no_mini(client, make_user, auth_as):
    problema = {"chave": "problemas", "estado": "erro", "detalhe": "", "o_que_fazer": "",
                "dados": {"lista": [
        {"quando": "2026-09-30 12:26", "tarefa": "código do sei", "problema": "não chegou",
         "pergunta": "encaminhar", "bloqueia": True, "chave": "codigo_sei"},
        {"quando": "2026-09-30 12:00", "tarefa": "Shopee parou", "problema": "modal",
         "pergunta": "conferir", "bloqueia": False, "chave": None},
    ]}}
    resumo = _resumo()
    resumo["itens"].append(problema)
    assert (await client.post("/api/denuncia/sync/robo", json=resumo, headers=H)).status_code == 200

    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    oc = (await client.get("/api/denuncia/robo")).json()["ocorrencias"]
    sei = next(o for o in oc if o["titulo"] == "código do sei")
    shopee = next(o for o in oc if o["titulo"] == "Shopee parou")
    r = await client.post("/api/denuncia/robo/ocorrencias/tratar", json={"chave": sei["chave"]})
    assert r.status_code == 403

    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    r = await client.post("/api/denuncia/robo/ocorrencias/tratar", json={"chave": "rm -rf"})
    assert r.status_code == 422
    for o in (sei, shopee):
        r = await client.post("/api/denuncia/robo/ocorrencias/tratar",
                              json={"chave": o["chave"], "titulo": o["titulo"],
                                    "robo_chave": o["robo_chave"]})
        assert r.status_code == 200, r.text
    j = (await client.get("/api/denuncia/robo")).json()
    assert not [o for o in j["ocorrencias"] if o["origem"] == "robo"]
    # só o que tem chave própria no robô vira comando pro mini
    cmds = (await client.get("/api/denuncia/sync/robo/comandos", headers=H)).json()["comandos"]
    assert [(c["tipo"], c["dados"]) for c in cmds] == [("resolver", {"chave": "codigo_sei"})]



# ───────────────────────────────── visão por loja (01/10/2026)


async def test_anuncios_por_loja_soma_vendas_e_abre_a_loja(client, make_user, auth_as):
    await _carga(client)
    r = await client.post(
        "/api/denuncia/sync/anuncios",
        json={"linhas": [
            _anuncio("B1", shop_id="222", loja="loja_y", vendas=300, grupo="GRUPO 2"),
            _anuncio("B2", shop_id="222", loja="loja_y", vendas=700, grupo="GRUPO 1",
                     situacao="fora do ar"),
            _anuncio("C1", shop_id=None, loja="sem id", vendas=1, grupo="GRUPO 2"),
        ]},
        headers=H,
    )
    assert r.status_code == 200, r.text
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    j = (await client.get("/api/denuncia/anuncios/lojas")).json()
    lojas = {x["loja"]: x for x in j["itens"]}
    # loja_x: A1 (50) + A2 (5); A3 descartado e A4 própria ficam fora, como na lista
    assert lojas["loja_x"]["anuncios"] == 2 and lojas["loja_x"]["vendas"] == 55
    assert lojas["loja_x"]["denuncias"] == 3 and lojas["loja_x"]["com_denuncia"] == 2
    y = lojas["loja_y"]
    assert (y["anuncios"], y["vendas"], y["nosso"], y["diversos"], y["no_ar"], y["fora_do_ar"]) == (
        2, 1000, 1, 1, 1, 1)
    assert [x["loja"] for x in j["itens"]][:2] == ["loja_y", "loja_x"]   # mais vendas primeiro
    assert lojas["sem id"]["chave"] == "_sem"
    assert j["numeros"]["total"] == 5 and j["total"] == 3
    # abrir a loja: a lista de sempre filtrada por ela
    def ids(r):
        return sorted(x["id"] for x in r.json()["itens"])
    assert ids(await client.get("/api/denuncia/anuncios", params={"loja": "222"})) == ["B1", "B2"]
    assert ids(await client.get("/api/denuncia/anuncios", params={"loja": "_sem"})) == ["C1"]
    # os filtros de cima valem: só o Nosso
    j = (await client.get("/api/denuncia/anuncios/lojas", params={"grupo": "GRUPO 1"})).json()
    assert {x["loja"]: x["anuncios"] for x in j["itens"]} == {"loja_x": 2, "loja_y": 1}


async def test_denuncias_por_loja(client, make_user, auth_as):
    await _carga(client)
    await client.post(
        "/api/denuncia/sync/denuncias",
        json={"linhas": [
            {"id": 4, "anuncio_id": "A2", "canal": "Mercado Livre", "protocolo": None,
             "data": "2026-09-30", "situacao": "Improcedente", "resultado": "Improcedente",
             "tipo": "normal"},
            {"id": 5, "anuncio_id": "A1", "canal": "Mercado Livre", "protocolo": None,
             "data": "2026-10-01", "situacao": "Procedente", "resultado": "Anúncio removido",
             "tipo": "normal"},
        ]},
        headers=H,
    )
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    j = (await client.get("/api/denuncia/denuncias/lojas")).json()
    assert j["total"] == 1
    x = j["itens"][0]
    # P1 (Shopee, cobre A1 e A2) conta 1; Anatel SEI 1; ML 2
    assert (x["loja"], x["denuncias"], x["removidas"], x["recusadas"], x["aguardando"]) == (
        "loja_x", 4, 1, 1, 2)
    assert x["canais"] == {"Shopee": 1, "Anatel SEI": 1, "Mercado Livre": 2}
    assert x["anuncios"] == 2 and x["anuncios_no_ar"] == 1 and x["ultima"].startswith("2026-10-01")
    j = (await client.get("/api/denuncia/denuncias/lojas",
                          params={"canal": "Mercado Livre"})).json()
    assert j["itens"][0]["denuncias"] == 2
    j = (await client.get("/api/denuncia/denuncias", params={"loja": "111"})).json()
    assert j["total"] == 4
    r = await client.get("/api/denuncia/denuncias", params={"loja": "999"})
    assert r.json()["total"] == 0


def test_painel_status_na_loja_e_na_anatel():
    """01/10 (Vinicius): o que a loja fez com a denúncia e onde o anúncio está no caminho da
    Anatel — o Nosso só vai depois da recusa; o Diversos vai sem denúncia na loja; sem o
    print da página não vai."""
    from app.services import denuncia_painel as p

    nosso = {"situacao": "ativo", "grupo": "GRUPO 1", "hom": "08216-25-18234",
             "marketplace": "Shopee"}
    diversos = {**nosso, "grupo": "GRUPO 2", "hom": "04814-15-08787"}
    loja = lambda *ds: p.status_loja(list(ds))  # noqa: E731
    def den(data, situacao, resultado):
        return {"canal": "Shopee", "data": data, "situacao": situacao, "resultado": resultado}
    pend = den("2026-09-20", "Em análise", "Aguardando")
    rec = den("2026-09-25", "Improcedente", "Improcedente")
    rem = den("2026-09-22", "Procedente", "Anúncio removido")
    assert loja()["chave"] == "nao"
    assert loja(pend)["chave"] == "aguardando"
    assert loja(pend, rec)["chave"] == "recusou" and loja(pend, rec)["tentativas"] == 2
    assert loja(rec, rem)["chave"] == "removido"   # removido vale mesmo com recusa antes
    # Anatel não é loja
    assert loja({"canal": "Anatel SEI", "data": "2026-09-30"})["chave"] == "nao"
    # a resposta já chegou e o robô confere o anúncio; no Diversos a denúncia velha é "antiga"
    conf = {**pend, "resultado_nota": "ML respondeu em 2026-09-21 18:33: 'não identificamos…' — conferindo"}
    assert p.status_loja([conf])["chave"] == "conferindo"
    # Diversos (não é mais denunciado nas lojas): resposta de recusa = recusou; pendente = em branco
    assert p.status_loja([pend], "GRUPO 2")["chave"] == "vazio"
    assert p.status_loja([conf], "GRUPO 2")["chave"] == "recusou"
    assert p.status_loja([rec], "GRUPO 2")["chave"] == "recusou"   # desfecho continua valendo
    # 06/10 (Vinicius): o Nosso vai à Anatel sem esperar a loja recusar (denúncia nas lojas parada desde 03/10)
    assert p.status_anatel(nosso, [conf], p.status_loja([conf]), True)["chave"] == "fila"

    def anatel(a, ds, tem_print=True):
        return p.status_anatel(a, ds, p.status_loja(ds), tem_print)["chave"]
    sei = {"canal": "Anatel SEI", "protocolo": "53500.144118/2026-11", "data": "2026-10-01"}
    assert anatel(nosso, [pend]) == "fila"
    assert anatel(nosso, []) == "fila"
    assert anatel(nosso, [], tem_print=False) == "falta_print"
    assert anatel(nosso, [rec]) == "fila"
    assert anatel(nosso, [rec], tem_print=False) == "falta_print"
    assert anatel(nosso, [rem]) == "nada"
    assert anatel(diversos, []) == "fila"                     # Diversos sem denúncia na loja vai
    assert anatel({**diversos, "hom": ""}, []) == "nada"      # sem nº declarado não cabe
    assert anatel({**diversos, "hom": "", "marketplace": "TikTok Shop"}, []) == "fila"
    assert anatel({**diversos, "situacao": "fora do ar"}, []) == "nada"
    st = p.status_anatel(diversos, [pend, sei], p.status_loja([pend]), False)
    assert st["chave"] == "processo" and st["protocolo"] == "53500.144118/2026-11"
    assert p.rotular(st, p.ANATEL)["rotulo"] == "enviada" and st["fase"] == "enviada"
    # 07/10: "falta o print" não aparece mais — é "na fila" (a chave segue separada pro robô)
    assert p.rotular(p.status_anatel(nosso, [], loja(), False), p.ANATEL)["rotulo"] == "na fila"
    # 05/10: o passo 1 lê o andamento no SEI — a etiqueta diz a fase (a chave segue "processo")
    fisc = {**sei, "status_anatel": "Em tratamento", "status_anatel_area": "GR07FI2 - Fiscalização",
            "status_anatel_em": "2026-10-02"}
    st = p.rotular(p.status_anatel(diversos, [fisc], p.status_loja([]), True), p.ANATEL)
    assert (st["chave"], st["rotulo"], st["area"], st["desde"], st["fase"]) == (
        "processo", "em análise", "GR07FI2 - Fiscalização", "2026-10-02", "em_analise")
    resp = {**fisc, "status_anatel": "Respondida — analisar"}
    st = p.rotular(p.status_anatel(diversos, [resp], p.status_loja([]), True), p.ANATEL)
    assert (st["rotulo"], st["tom"], st["fase"]) == ("respondida", "warning", "respondida")
    # 07/10: a resposta veio no Anatel Consumidor e o processo do SEI segue em análise — a tela mostra "respondida"
    # com o protocolo da resposta; sem SEI, idem (a chave segue "fila" pro robô)
    cons = {"canal": "Anatel", "protocolo": "202609144379840", "data": "2026-09-14",
            "status_anatel": "Respondida — analisar", "status_anatel_em": "2026-09-29"}
    st = p.rotular(p.status_anatel(diversos, [fisc, cons], p.status_loja([]), True), p.ANATEL)
    assert (st["chave"], st["rotulo"], st["protocolo"], st["resposta_protocolo"]) == (
        "processo", "respondida", "53500.144118/2026-11", "202609144379840")
    st = p.rotular(p.status_anatel(diversos, [cons], p.status_loja([]), True), p.ANATEL)
    assert (st["chave"], st["rotulo"], st["fase"]) == ("fila", "respondida", "respondida")
    exig = {**sei, "status_anatel": "Exigência", "status_anatel_em": "2026-09-01"}
    st = p.status_anatel(diversos, [exig, cons], p.status_loja([]), True)
    assert st["fase"] == "complemento"   # pedido de complemento vale por cima da resposta
    lojas = p.somar_lojas([
        {"marketplace": "Shopee", "shop_id": "1", "loja_st": {"chave": "nao"}, "anatel_st": st},
        {"marketplace": "Shopee", "shop_id": "1", "loja_st": {"chave": "nao"},
         "anatel_st": p.status_anatel(diversos, [], p.status_loja([]), False)},
    ])
    assert lojas[0]["anatel_fases"] == {"complemento": 1, "na_fila": 1}


async def test_painel_junta_anuncios_e_denuncias(client, make_user, auth_as):
    await _carga(client)
    r = await client.post(
        "/api/denuncia/sync/anuncios",
        json={"linhas": [
            _anuncio("B1", shop_id="222", loja="loja_y", vendas=300, grupo="GRUPO 2",
                     hom="04814-15-08787"),
            _anuncio("B2", shop_id="222", loja="loja_y", vendas=700, grupo="GRUPO 1"),
            _anuncio("B3", shop_id="222", loja="loja_y", vendas=1, grupo="GRUPO 1"),
        ]},
        headers=H,
    )
    assert r.status_code == 200, r.text
    await client.post(
        "/api/denuncia/sync/denuncias",
        json={"linhas": [
            {"id": 10, "anuncio_id": "B2", "canal": "Shopee", "data": "2026-09-20",
             "situacao": "Improcedente", "resultado": "Improcedente", "tipo": "normal"},
            {"id": 11, "anuncio_id": "B1", "canal": "Anatel SEI", "protocolo": "53500.1/2026-1",
             "data": "2026-10-01", "situacao": "Enviada", "resultado": "Aguardando"},
            {"id": 12, "anuncio_id": "B3", "canal": "Anatel SEI", "protocolo": "53500.1/2026-1",
             "data": "2026-10-01", "situacao": "Enviada", "resultado": "Aguardando"},
        ]},
        headers=H,
    )
    await client.post(
        "/api/denuncia/sync/provas",
        json={"linhas": [{"id": 90, "anuncio_id": "B2", "tipo": "Captura no ato",
                          "nome_original": "c.png"}]},
        headers=H,
    )
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    j = (await client.get("/api/denuncia/painel")).json()
    lojas = {x["loja"]: x for x in j["itens"]}
    y = lojas["loja_y"]
    assert (y["anuncios"], y["vendas"], y["nosso"], y["diversos"]) == (3, 1001, 2, 1)
    assert y["na_loja"]["recusou"] == 1 and y["na_loja"]["nao"] == 2
    # B2 (Nosso, recusou, com print) na fila; B1 e B3 com o mesmo processo SEI
    assert y["na_anatel"]["fila"] == 1 and y["na_anatel"]["processo"] == 2
    assert y["processos"] == ["53500.1/2026-1"]
    assert j["numeros"]["processos"] == 1 and j["numeros"]["na_loja"]["recusou"] == 1
    # loja_x: A1 com denúncia Shopee "Enviada" → aguardando; o SEI da carga não tem protocolo
    assert lojas["loja_x"]["na_loja"]["aguardando"] == 2
    # o caso da carga (CASO-001, anúncio A1) aparece na loja
    assert [k["codigo"] for k in lojas["loja_x"]["casos"]] == ["CASO-001"]
    # por anúncio, filtrando o que está na fila da Anatel
    j = (await client.get("/api/denuncia/painel",
                          params={"visao": "anuncios", "na_anatel": "fila"})).json()
    assert [x["id"] for x in j["itens"]] == ["B2"]
    assert j["itens"][0]["loja_st"]["rotulo"] == "recusou"
    assert j["itens"][0]["anatel_st"]["rotulo"] == "na fila"
    j = (await client.get("/api/denuncia/painel",
                          params={"visao": "anuncios", "loja": "222", "ordem": "vendas"})).json()
    assert [x["id"] for x in j["itens"]] == ["B2", "B1", "B3"]
    # a ficha junta tudo: status e os outros anúncios da mesma petição
    f = (await client.get("/api/denuncia/anuncios/B1")).json()
    assert f["status"]["na_anatel"]["chave"] == "processo"
    assert [x["id"] for x in f["junto"]["Anatel SEI|53500.1/2026-1"]] == ["B3"]
    assert f["denuncias"][0]["id"] == 11


async def test_anexar_prova_no_caso_e_o_mini_entrega(client, make_user, auth_as, pasta_uploads):
    """01/10 (Vinicius: "chegou o produto, onde eu vou colocar as provas?"): anexa na ficha do
    caso; o mini busca, baixa e marca entregue (o arquivo daqui some)."""
    await _carga(client)
    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    r = await client.post("/api/denuncia/casos/7/anexos", data={"tipo": "nfe", "obs": "NF da compra"},
                          files={"arquivo": ("nf.pdf", b"%PDF-1.4 nota", "application/pdf")})
    assert r.status_code == 200, r.text
    a = r.json()["anexos"][0]
    assert (a["tipo_prova"], a["anuncio_id"], a["tem_arquivo"], a["entregue_em"]) == ("NF-e", "A1", True, None)
    # vídeo só como link do MEGA (com a chave)
    r = await client.post("/api/denuncia/casos/7/anexos", data={"tipo": "video", "link": "https://youtu.be/x"})
    assert r.status_code == 422
    r = await client.post("/api/denuncia/casos/7/anexos",
                          data={"tipo": "video", "link": "https://mega.nz/file/AbC#chave"})
    assert r.status_code == 200 and r.json()["anexos"][0]["link"].startswith("https://mega.nz/")
    r = await client.post("/api/denuncia/casos/7/anexos", data={"tipo": "foto"})
    assert r.status_code == 422   # foto sem arquivo
    # a ficha do caso mostra os anexos e os tipos
    f = (await client.get("/api/denuncia/casos/7")).json()
    assert len(f["anexos"]) == 2 and any(t["chave"] == "devolucao" for t in f["tipos_anexo"])
    # o mini: pendentes, baixa o arquivo e responde
    pend = (await client.get("/api/denuncia/sync/anexos", headers=H)).json()["anexos"]
    assert [x["tipo"] for x in pend] == ["nfe", "video"]
    nf = pend[0]
    r = await client.get(f"/api/denuncia/sync/anexos/{nf['id']}/arquivo", headers=H)
    assert r.status_code == 200 and r.content == b"%PDF-1.4 nota"
    r = await client.post(f"/api/denuncia/sync/anexos/{nf['id']}", json={"ok": True, "resultado": "prova #900"},
                          headers=H)
    assert r.status_code == 200
    pend = (await client.get("/api/denuncia/sync/anexos", headers=H)).json()["anexos"]
    assert [x["tipo"] for x in pend] == ["video"]
    assert not list((pasta_uploads / "denuncia" / "anexos").glob(f"{nf['id']}.*"))
    # sem permissão de editar não anexa
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    r = await client.post("/api/denuncia/casos/7/anexos", data={"tipo": "nfe"},
                          files={"arquivo": ("nf.pdf", b"x", "application/pdf")})
    assert r.status_code == 403


async def test_caso_extra_compra_e_processo(client, make_user, auth_as):
    """01/10 (Vinicius): onde comprou, pedido, previsão de entrega; nº do processo, link do
    Jusbrasil e a última movimentação — preenchidos na ficha do caso."""
    await _carga(client)
    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    r = await client.put("/api/denuncia/casos/7/extra", json={
        "compra_data": "2026-09-29", "compra_loja": "loja_x (Shopee)", "compra_pedido": "2609ABC",
        "compra_previsao": "2026-10-05",
        "processo_numero": "1001234-56.2026.8.26.0100",
        "processo_link": "https://www.jusbrasil.com.br/processos/123",
        "mov_data": "2026-10-01", "mov_texto": "Distribuído", "mov_status": "Em andamento"})
    assert r.status_code == 200, r.text
    e = (await client.get("/api/denuncia/casos")).json()["itens"][0]["extra"]
    assert e["compra_previsao"] == "2026-10-05" and e["processo_numero"].startswith("1001234")
    assert e["compra_data"] == "2026-09-29"
    assert (await client.get("/api/denuncia/casos/7")).json()["extra"]["mov_status"] == "Em andamento"
    # só o que vem muda; "" apaga
    r = await client.put("/api/denuncia/casos/7/extra", json={"mov_status": ""})
    assert r.json()["extra"]["mov_status"] is None and r.json()["extra"]["mov_texto"] == "Distribuído"
    assert (await client.put("/api/denuncia/casos/7/extra", json={"mov_data": "01/10"})).status_code == 422
    assert (await client.put("/api/denuncia/casos/7/extra",
                             json={"processo_link": "jusbrasil.com"})).status_code == 422
    assert (await client.put("/api/denuncia/casos/99/extra", json={})).status_code == 404


async def test_compras_aguardando_e_rastreio_do_robo(client, make_user, auth_as):
    """16/10 (Vinicius: "ele precisaria ir nesses casos que ta aguardando produto… pega no pedido a
    ultima localizacao e status"): o robô pede a lista dos casos "Aguardando produto", lê o pedido
    no perfil 50 e devolve. Previsão lida sobrescreve; nº do pedido corrigido; entregue → Produto
    recebido."""
    await _carga(client)
    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    assert (await client.get("/api/denuncia/sync/compras/aguardando")).status_code == 401
    # o caso 7 tem compra "Recebido" do mini → Produto recebido: não está aguardando
    assert (await client.get("/api/denuncia/sync/compras/aguardando", headers=H)).json()["casos"] == []
    await client.put("/api/denuncia/casos/7/status", json={"status": "Aguardando produto"})
    await client.put("/api/denuncia/casos/7/extra", json={
        "compra_pedido": "261015M6W8F0TN", "compra_previsao": "2026-10-30", "compra_data": "2026-10-14"})
    casos = (await client.get("/api/denuncia/sync/compras/aguardando", headers=H)).json()["casos"]
    assert [(c["id"], c["marketplace"], c["shop_id"], c["pedido"], c["compra_data"]) for c in casos] == [
        (7, "Shopee", "111", "261015M6W8F0TN", "2026-10-14")]

    r = await client.post("/api/denuncia/sync/compras/rastreio", headers=H, json={"leituras": [
        {"caso_id": 7, "pedido": "261015M6W8F0TM", "situacao": "A caminho",
         "localizacao": "Seu pedido saiu do centro logístico: Maringá - PR",
         "evento_em": "2026-10-16T08:20:00", "rastreio": "BR268604936933M",
         "previsao": "2026-10-21", "previsao_texto": "entre 18/10 e 21/10", "entregue": False},
        {"caso_id": 999, "situacao": "A caminho"}, "lixo"]})
    assert r.status_code == 200, r.text
    assert r.json() == {"atualizados": ["CASO-001"], "produto_recebido": []}
    c = (await client.get("/api/denuncia/casos")).json()["itens"][0]
    e = c["extra"]
    assert c["status"] == "Aguardando produto"
    assert (e["compra_pedido"], e["compra_previsao"], e["compra_situacao"]) == ("261015M6W8F0TM", "2026-10-21", "A caminho")
    assert e["compra_localizacao"].endswith("Maringá - PR") and e["compra_rastreio"] == "BR268604936933M"
    assert e["compra_evento_em"] == "2026-10-16T11:20:00+00:00" and e["compra_lido_em"]   # 08:20 de Brasília
    assert e["compra_previsao_texto"] == "entre 18/10 e 21/10"

    # entregue: vira Produto recebido (por cima do ✋ "Aguardando produto") e sai da lista do robô
    r = await client.post("/api/denuncia/sync/compras/rastreio", headers=H, json={"leituras": [
        {"caso_id": 7, "situacao": "Entregue", "localizacao": "Pedido entregue", "entregue": True,
         "entregue_em": "2026-10-17"}]})
    assert r.json()["produto_recebido"] == ["CASO-001"]
    c = (await client.get("/api/denuncia/casos")).json()["itens"][0]
    assert c["status"] == "Produto recebido" and c["extra"]["compra_entregue_em"] == "2026-10-17"
    assert c["extra"]["status_manual_por"] == "robô (pedido entregue)"
    assert c["extra"]["compra_rastreio"] == "BR268604936933M"   # leitura sem rastreio não apaga o que havia
    assert (await client.get("/api/denuncia/sync/compras/aguardando", headers=H)).json()["casos"] == []
    # status escolhido à mão diferente de "Aguardando produto" não é trocado pelo robô
    await client.put("/api/denuncia/casos/7/status", json={"status": "Com jurídico", "juridico_data": "2026-10-17"})
    r = await client.post("/api/denuncia/sync/compras/rastreio", headers=H, json={"leituras": [
        {"caso_id": 7, "situacao": "Entregue", "entregue": True}]})
    assert r.json()["produto_recebido"] == []
    assert (await client.post("/api/denuncia/sync/compras/rastreio", headers=H, json={"leituras": "x"})).status_code == 422


async def test_caso_status_trocado_a_mao(client, make_user, auth_as):
    """06/10 (Vinicius: "clicar no status e conseguir trocar… o caso 2 já foi enviado ao jurídico"):
    o escolhido à mão vale por cima do automático; "Com jurídico" pede a data do envio."""
    await _carga(client)
    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))

    async def caso7():
        return (await client.get("/api/denuncia/casos")).json()["itens"][0]

    assert (await caso7())["status"] == "Produto recebido"
    # Com jurídico sem data (o mini não tem) → pede a data
    r = await client.put("/api/denuncia/casos/7/status", json={"status": "Com jurídico"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "denuncia_juridico_sem_data"
    r = await client.put("/api/denuncia/casos/7/status", json={"status": "Com jurídico", "juridico_data": "2026-09-15"})
    assert r.status_code == 200, r.text
    c = await caso7()
    assert (c["status"], c["status_auto"], c["juridico_enviado_em"]) == ("Com jurídico", "Com jurídico", "2026-09-15")
    assert c["extra"]["status_manual"] == "Com jurídico" and c["extra"]["status_manual_por"]
    d = (await client.get("/api/denuncia/casos/7")).json()
    assert d["status_tela"] == "Com jurídico" and d["caso"]["juridico_enviado_em"] == "2026-09-15"
    assert d["status_auto"] == "Com jurídico"
    # voltar ao automático: a data do envio é fato, segue "Com jurídico"
    r = await client.put("/api/denuncia/casos/7/status", json={"status": None})
    assert r.json()["extra"]["status_manual"] is None
    assert (await caso7())["status"] == "Com jurídico"
    # status de antes do jurídico vale por cima e apaga a data digitada aqui
    r = await client.put("/api/denuncia/casos/7/status", json={"status": "Aguardando produto"})
    c = await caso7()
    assert (c["status"], c["status_auto"], c["juridico_enviado_em"]) == ("Aguardando produto", "Produto recebido", None)
    j = (await client.get("/api/denuncia/casos")).json()
    assert j["por_status"] == {"Aguardando produto": 1}
    d = (await client.get("/api/denuncia/casos/7")).json()
    assert (d["status_tela"], d["status_auto"]) == ("Aguardando produto", "Produto recebido")
    assert (await client.put("/api/denuncia/casos/7/status", json={"status": "Qualquer"})).status_code == 422
    assert (await client.put("/api/denuncia/casos/7/status",
                             json={"status": "Com jurídico", "juridico_data": "15/09"})).status_code == 422
    assert (await client.put("/api/denuncia/casos/99/status", json={"status": "Aberto"})).status_code == 404
    # quem só vê não troca
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    assert (await client.put("/api/denuncia/casos/7/status", json={"status": "Aberto"})).status_code == 403


Y = {"lojas": [{"marketplace": "Shopee", "shop_id": "222"}]}


async def test_criar_caso_por_loja_e_excluir(client, make_user, auth_as):
    """01/10: "criar" / "enviar para caso" pede ao mini um caso por loja (todos os anúncios dela);
    a lixeira estorna — a loja volta a ficar sem caso."""
    await _carga(client)  # loja_x (111): A1 já tem o CASO-001
    await client.post(
        "/api/denuncia/sync/anuncios",
        json={"linhas": [
            _anuncio("B1", shop_id="222", loja="loja_y", vendas=300, preco=999.9,
                     preco_em="2026-10-01 10:00:00"),
            _anuncio("B2", shop_id="222", loja="loja_y", vendas=700, situacao="fora do ar"),
            _anuncio("B3", shop_id="222", loja="loja_y", vendas=5, grupo="GRUPO 2"),
            _anuncio("B4", shop_id="222", loja="loja_y", propria=1),
        ]},
        headers=H,
    )
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    r = await client.post("/api/denuncia/casos/criar", json={"lojas": [{"shop_id": "222"}]})
    assert r.status_code == 403

    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    assert (await client.post("/api/denuncia/casos/criar", json={"lojas": []})).status_code == 422
    r = await client.post("/api/denuncia/casos/criar", json={"lojas": [
        *Y["lojas"], {"marketplace": "Shopee", "shop_id": "111"}]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["criados"] == [{"loja": "loja_y", "shop_id": "222", "anuncios": 3}]
    assert j["pulados"][0]["motivo"].startswith("já tem caso (CASO-001")

    # o mini recebe o pedido: principal = o mais vendido NO AR; a loja própria fica de fora
    cmds = (await client.get("/api/denuncia/sync/robo/comandos", headers=H)).json()["comandos"]
    assert [(c["tipo"], c["dados"]["anuncio_ids"]) for c in cmds] == [
        ("criar_caso", ["B1", "B3", "B2"])]
    # enquanto isso a loja aparece "criando…" e não deixa pedir de novo
    lojas = {x["loja"]: x for x in (await client.get("/api/denuncia/painel")).json()["itens"]}
    assert lojas["loja_y"]["caso_pendente"] is True
    assert lojas["loja_y"]["casos"] == []
    r = await client.post("/api/denuncia/casos/criar", json=Y)
    assert r.json()["pulados"][0]["motivo"] == "o caso já está sendo criado"

    # o mini abre o Caso 008 da loja e a cópia traz: vale para TODOS os anúncios da loja
    await client.post(f"/api/denuncia/sync/robo/comandos/{cmds[0]['id']}",
                      json={"ok": True, "resultado": "Caso 008 aberto"}, headers=H)
    await client.post(
        "/api/denuncia/sync/casos",
        json={"linhas": [
            {"id": 7, "codigo": "CASO-001", "anuncio_id": "A1", "titulo": "Caso 1",
             "status": "Com jurídico", "aberto_em": "2026-09-15"},
            {"id": 8, "codigo": "Caso 008", "anuncio_id": "B1", "titulo": "loja_y · 3 anúncios",
             "status": "Aberto", "aberto_em": "2026-10-01", "shop_id": "222",
             "marketplace": "Shopee", "anuncios": '["B1", "B3", "B2"]'},
        ]},
        headers=H,
    )
    j = (await client.get("/api/denuncia/painel",
                          params={"visao": "anuncios", "loja": "222"})).json()
    assert {x["id"]: [k["codigo"] for k in x["casos"]] for x in j["itens"]} == {
        "B1": ["Caso 008"], "B2": ["Caso 008"], "B3": ["Caso 008"]}
    lojas = {x["loja"]: x for x in (await client.get("/api/denuncia/painel")).json()["itens"]}
    assert [k["codigo"] for k in lojas["loja_y"]["casos"]] == ["Caso 008"]
    assert lojas["loja_y"]["caso_pendente"] is False
    casos = (await client.get("/api/denuncia/casos")).json()["itens"]
    c8 = next(c for c in casos if c["id"] == 8)
    assert (c8["n_anuncios"], c8["por_loja"], c8["loja"]) == (3, True, "loja_y")
    # 02/10: certificado na aba Casos — no caso por loja, quantos de cada
    assert (c8["grupo"], c8["nosso"], c8["diversos"]) == ("GRUPO 1", 2, 1)
    assert (c8["preco"], c8["preco_em"]) == (999.9, "2026-10-01 10:00:00")  # lista de compra
    d = (await client.get("/api/denuncia/casos/8")).json()
    assert [x["id"] for x in d["anuncios_do_caso"]] == ["B1", "B3", "B2"]
    f = (await client.get("/api/denuncia/anuncios/B3")).json()
    assert f["casos"][0]["codigo"] == "Caso 008"

    # lixeira: some na hora; o mini recebe o pedido
    r = await client.post("/api/denuncia/casos/8/excluir", json={})
    assert r.status_code == 200, r.text
    assert [c["id"] for c in (await client.get("/api/denuncia/casos")).json()["itens"]] == [7]
    lojas = {x["loja"]: x for x in (await client.get("/api/denuncia/painel")).json()["itens"]}
    assert lojas["loja_y"]["casos"] == []
    cmds = (await client.get("/api/denuncia/sync/robo/comandos", headers=H)).json()["comandos"]
    assert [(c["tipo"], c["dados"]["caso_id"]) for c in cmds] == [("excluir_caso", 8)]
    # o mini estorna (status Excluído, sem anúncio) e a cópia traz: continua fora, sem apagar
    await client.post(f"/api/denuncia/sync/robo/comandos/{cmds[0]['id']}",
                      json={"ok": True, "resultado": "Caso 008 excluído"}, headers=H)
    await client.post(
        "/api/denuncia/sync/casos",
        json={"linhas": [{"id": 8, "codigo": "Caso 008", "anuncio_id": None, "status": "Excluído",
                          "excluido_anuncio_id": "B1", "shop_id": "222", "anuncios": '["B1"]'}]},
        headers=H,
    )
    assert [c["id"] for c in (await client.get("/api/denuncia/casos")).json()["itens"]] == [7]
    assert (await client.post("/api/denuncia/casos/8/excluir", json={})).status_code == 409
    # e a loja pode ganhar caso de novo
    r = await client.post("/api/denuncia/casos/criar", json=Y)
    assert r.json()["criados"][0]["anuncios"] == 3


async def test_criar_caso_que_falhou_aparece(client, make_user, auth_as):
    await _carga(client)
    await client.post("/api/denuncia/sync/anuncios",
                      json={"linhas": [_anuncio("B1", shop_id="222", loja="loja_y")]}, headers=H)
    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    await client.post("/api/denuncia/casos/criar", json=Y)
    cmd = (await client.get("/api/denuncia/sync/robo/comandos", headers=H)).json()["comandos"][0]
    await client.post(f"/api/denuncia/sync/robo/comandos/{cmd['id']}",
                      json={"ok": False, "resultado": "erro: 404 sem anúncio"}, headers=H)
    j = (await client.get("/api/denuncia/painel")).json()
    assert j["falhas_caso"][0]["texto"] == "criar o caso da loja loja_y"
    assert "404" in j["falhas_caso"][0]["resultado"]
    lojas = {x["loja"]: x for x in j["itens"]}
    assert lojas["loja_y"]["caso_pendente"] is False


async def test_criar_caso_deixa_descartado_de_fora(client, make_user, auth_as):
    """13/10 (Caso 010, MARFIM_SHOP): o itel A90 descartado vendia mais e virou o principal no lugar
    do A17 Pro Max — o descartado pelo robô não entra no caso."""
    await client.post(
        "/api/denuncia/sync/anuncios",
        json={"linhas": [
            _anuncio("M1", shop_id="333", loja="marfim", vendas=378, grupo="DESCARTADO"),
            _anuncio("M2", shop_id="333", loja="marfim", vendas=200),
            _anuncio("Z1", shop_id="444", loja="so_itel", vendas=50, grupo="DESCARTADO"),
        ]},
        headers=H,
    )
    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    r = await client.post("/api/denuncia/casos/criar", json={"lojas": [
        {"marketplace": "Shopee", "shop_id": "333"}, {"marketplace": "Shopee", "shop_id": "444"}]})
    j = r.json()
    assert j["criados"] == [{"loja": "marfim", "shop_id": "333", "anuncios": 1}]
    assert j["pulados"] == [{"loja": "so_itel", "motivo": "só tem anúncios descartados pelo robô"}]
    cmds = (await client.get("/api/denuncia/sync/robo/comandos", headers=H)).json()["comandos"]
    assert [c["dados"]["anuncio_ids"] for c in cmds] == [["M2"]]


async def test_trocar_anuncio_principal_do_caso(client, make_user, auth_as):
    """13/10 (Caso 008, morcego_cell): na Lista de compra a pessoa escolhe o anúncio do caso que
    vai comprar (o WP60, não o WP58 Pro que vendia mais) — o DaVinci pede ao mini; só antes da
    compra."""
    await client.post(
        "/api/denuncia/sync/anuncios",
        json={"linhas": [
            _anuncio("W58", shop_id="555", loja="morcego", vendas=473, hom="09604-24-17288"),
            _anuncio("W60", shop_id="555", loja="morcego", vendas=195, preco=2327.6),
            _anuncio("OUT", shop_id="999", loja="outra"),
        ]},
        headers=H,
    )
    caso = {"id": 8, "codigo": "Caso 008", "anuncio_id": "W58", "titulo": "morcego · 2 anúncios",
            "status": "Aberto", "aberto_em": "2026-10-13", "shop_id": "555",
            "marketplace": "Shopee", "anuncios": '["W58", "W60"]'}
    await client.post("/api/denuncia/sync/casos", json={"linhas": [caso]}, headers=H)
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    r = await client.post("/api/denuncia/casos/8/principal", json={"anuncio_id": "W60"})
    assert r.status_code == 403

    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    # a ficha traz os anúncios do caso para escolher (com o certificado de cada)
    d = (await client.get("/api/denuncia/casos/8")).json()
    assert [(a["id"], a["hom"]) for a in d["anuncios_do_caso"]] == [
        ("W58", "09604-24-17288"), ("W60", "09604-24-17288")]
    r = await client.post("/api/denuncia/casos/8/principal", json={"anuncio_id": "OUT"})
    assert r.json()["detail"]["code"] == "denuncia_anuncio_fora_do_caso"
    r = await client.post("/api/denuncia/casos/8/principal", json={"anuncio_id": "W58"})
    assert r.json() == {"ok": True, "ja_e": True}
    r = await client.post("/api/denuncia/casos/8/principal", json={"anuncio_id": "W60"})
    assert r.status_code == 200, r.text

    cmds = (await client.get("/api/denuncia/sync/robo/comandos", headers=H)).json()["comandos"]
    assert [(c["tipo"], c["dados"]) for c in cmds] == [("trocar_principal", {
        "caso_id": 8, "codigo": "Caso 008", "anuncio_id": "W60", "anterior": "W58"})]
    casos = (await client.get("/api/denuncia/casos")).json()
    assert casos["itens"][0]["trocando_para"] == "W60"

    # o mini troca e a cópia traz o caso com o principal novo: sai do "trocando…"
    await client.post(f"/api/denuncia/sync/robo/comandos/{cmds[0]['id']}",
                      json={"ok": True, "resultado": "Caso 008: principal W60"}, headers=H)
    await client.post("/api/denuncia/sync/casos", json={"linhas": [
        {**caso, "anuncio_id": "W60", "anuncios": '["W60", "W58"]'}]}, headers=H)
    casos = (await client.get("/api/denuncia/casos")).json()
    item = casos["itens"][0]
    assert (item["anuncio_id"], item["preco"], item["trocando_para"]) == ("W60", 2327.6, None)
    assert casos["falhas_caso"] == []

    # depois da compra de prova, não troca mais
    await client.post("/api/denuncia/sync/compras", json={"linhas": [
        {"id": 9, "anuncio_id": "W60", "caso_id": None, "status": "Aguardando entrega"},
    ]}, headers=H)
    r = await client.post("/api/denuncia/casos/8/principal", json={"anuncio_id": "W58"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "denuncia_caso_ja_tem_compra")


async def test_trocar_principal_que_falhou_aparece(client, make_user, auth_as):
    await client.post("/api/denuncia/sync/anuncios", json={"linhas": [
        _anuncio("W58", shop_id="555", loja="morcego"),
        _anuncio("W60", shop_id="555", loja="morcego"),
    ]}, headers=H)
    await client.post("/api/denuncia/sync/casos", json={"linhas": [
        {"id": 8, "codigo": "Caso 008", "anuncio_id": "W58", "status": "Aberto",
         "shop_id": "555", "marketplace": "Shopee", "anuncios": '["W58", "W60"]'}]}, headers=H)
    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    await client.post("/api/denuncia/casos/8/principal", json={"anuncio_id": "W60"})
    cmd = (await client.get("/api/denuncia/sync/robo/comandos", headers=H)).json()["comandos"][0]
    await client.post(f"/api/denuncia/sync/robo/comandos/{cmd['id']}",
                      json={"ok": False, "resultado": "erro: caso já tem compra"}, headers=H)
    j = (await client.get("/api/denuncia/casos")).json()
    assert j["itens"][0]["trocando_para"] is None
    assert [(f["texto"], f["resultado"]) for f in j["falhas_caso"]] == [
        ("trocar o anúncio do Caso 008", "erro: caso já tem compra")]


# ───────────────────────────────── relatório do dia (05/10/2026)


def _ontem():
    from datetime import UTC, datetime, timedelta
    from zoneinfo import ZoneInfo

    return (datetime.now(UTC).astimezone(ZoneInfo("America/Sao_Paulo")) - timedelta(days=1)).date()


async def _dia_do_robo(client, d):
    """Um dia com de tudo: 2 anúncios novos de concorrente (1 Nosso ML, 1 Diversos Shopee) + 1 de
    loja própria + 1 capa descartada + 1 de outro dia; 2 denúncias nas lojas (uma de novo), 1
    petição SEI com 2 anúncios, 3 respostas (removido, recusado, sem resposta) e o "Aguardando"
    de nascença; 1 saiu do ar; 2 prints; 2 anúncios conferidos (1 fora do ar)."""
    ant = "2026-09-01 10:00:00"
    r = await client.post("/api/denuncia/sync/anuncios", json={"linhas": [
        _anuncio("N1", marketplace="Mercado Livre", loja="ml_x", grupo="GRUPO 1",
                 visto_primeiro=f"{d} 06:10:00"),
        _anuncio("N2", loja="sh_y", grupo="GRUPO 2", visto_primeiro=f"{d} 07:00:00", preco=799.9),
        _anuncio("N3", propria=1, visto_primeiro=f"{d} 07:00:00"),
        _anuncio("N4", grupo="DESCARTADO", fora_escopo=1, visto_primeiro=f"{d} 07:00:00"),
        _anuncio("V1", loja="velha", grupo="GRUPO 2", visto_primeiro=ant,
                 situacao="fora do ar", saiu_em=f"{d} 23:31:07"),
        _anuncio("V2", loja="velha", grupo="GRUPO 2", visto_primeiro=ant),
    ]}, headers=H)
    assert r.status_code == 200, r.text
    r = await client.post("/api/denuncia/sync/denuncias", json={"linhas": [
        {"id": 1, "anuncio_id": "N2", "canal": "Shopee", "criado_em": f"{d} 22:10:00", "data": d,
         "resultado": "Aguardando", "resultado_em": f"{d} 22:10:00", "tentativa": 1},
        {"id": 2, "anuncio_id": "V2", "canal": "Mercado Livre", "criado_em": f"{d} 21:01:00",
         "data": d, "tentativa": 2},
        {"id": 3, "anuncio_id": "V2", "canal": "Anatel SEI", "criado_em": f"{d} 10:33:00",
         "data": d, "sei_peticionado_em": f"{d}T10:33:04", "sei_processo": "53500.1/2026-17"},
        {"id": 4, "anuncio_id": "V1", "canal": "Anatel SEI", "criado_em": f"{d} 10:33:00",
         "data": d, "sei_peticionado_em": f"{d}T10:33:04", "sei_processo": "53500.1/2026-17"},
        {"id": 5, "anuncio_id": "V1", "canal": "Shopee", "criado_em": ant, "data": "2026-09-01",
         "resultado": "Anúncio removido", "resultado_em": f"{d} 23:31:00"},
        {"id": 6, "anuncio_id": "V2", "canal": "Mercado Livre", "criado_em": ant,
         "data": "2026-09-01", "resultado": "Improcedente", "resultado_em": f"{d} 03:00:00"},
        {"id": 7, "anuncio_id": "V2", "canal": "Shopee", "criado_em": ant, "data": "2026-09-01",
         "resultado": "Sem resposta (prazo vencido)", "resultado_em": f"{d} 23:00:00"},
        {"id": 8, "anuncio_id": "V2", "canal": "Shopee", "criado_em": ant, "data": "2026-09-01",
         "resultado": "Improcedente", "resultado_em": "2026-09-02 10:00:00"},
        {"id": 9, "anuncio_id": "V2", "canal": "Mercado Livre", "criado_em": f"{d} 15:21:00", "data": d,
         "tentativa": 2, "obs": "RÉPLICA 1 · grupo 2 · perfil 78 (KIA, conta KIA ARTI) · cita o processo SEI X"},
    ]}, headers=H)
    assert r.status_code == 200, r.text
    await client.post("/api/denuncia/sync/provas", json={"linhas": [
        {"id": 1, "anuncio_id": "V2", "tipo": "Captura no ato", "enviado_em": f"{d} 01:00:00"},
        {"id": 2, "anuncio_id": "V2", "tipo": "Captura no ato", "enviado_em": f"{d} 01:00:00"},
        {"id": 3, "anuncio_id": "N2", "tipo": "Registro da denúncia",
         "enviado_em": f"{d} 22:10:00"},
        {"id": 4, "anuncio_id": "N2", "tipo": "Captura no ato", "enviado_em": ant},
    ]}, headers=H)
    await client.post("/api/denuncia/sync/verificacoes", json={"linhas": [
        {"id": 1, "anuncio_id": "V1", "ts": f"{d} 03:10:00", "situacao": "fora do ar"},
        {"id": 2, "anuncio_id": "V2", "ts": f"{d} 03:11:00", "situacao": "ativo"},
        {"id": 3, "anuncio_id": "V2", "ts": f"{d} 03:40:00", "situacao": "ativo"},
    ]}, headers=H)


async def test_relatorio_conta_o_dia_e_sai_em_excel(client, make_user, auth_as):
    from io import BytesIO

    from openpyxl import load_workbook

    d = _ontem().isoformat()
    await _dia_do_robo(client, d)
    auth_as(await make_user(permissions={}))
    assert (await client.get(f"/api/denuncia/relatorios/{d}")).status_code == 403
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    j = (await client.get(f"/api/denuncia/relatorios/{d}")).json()
    n = j["numeros"]
    assert j["parcial"] is False and j["fechado_em"]
    assert n["achou"]["total"] == 2
    assert n["achou"]["lojas_proprias"] == 1 and n["achou"]["descartados"] == 1
    assert n["achou"]["por_site"] == {"Mercado Livre": {"Nosso": 1, "Diversos": 0, "Outros": 0},
                                      "Shopee": {"Nosso": 0, "Diversos": 1, "Outros": 0}}
    # 05/10: a réplica conta nas denúncias do dia, separada das "de novo"
    assert n["denunciou"]["total"] == 3 and n["denunciou"]["de_novo"] == 1
    assert n["denunciou"]["replicas"] == 1
    assert n["anatel"]["lojas"] == 1 and n["anatel"]["anuncios"] == 2
    assert n["anatel"]["processos"][0]["processo"] == "53500.1/2026-17"
    assert n["anatel"]["processos"][0]["hora"] == "10:33"
    # o "Aguardando" que a denúncia ganha ao nascer não é resposta; a de outro dia também não
    assert n["respostas"]["total"] == 3
    assert n["respostas"]["por_site"]["Shopee"] == {
        "removidos": 1, "recusados": 0, "sem_resposta": 1, "outras": 0}
    assert n["respostas"]["por_site"]["Mercado Livre"]["recusados"] == 1
    assert n["sairam"]["total"] == 1 and n["sairam"]["lista"][0]["anuncio_id"] == "V1"
    assert n["prints"] == {"capturas": 2, "anuncios": 1, "registros": 1}
    assert n["conferidos"] == {"anuncios": 2, "fora_do_ar": 1}

    r = await client.get(f"/api/denuncia/relatorios/{d}/excel")
    assert r.status_code == 200
    assert f"robo-denuncia-{d}.xlsx" in r.headers["content-disposition"]
    wb = load_workbook(BytesIO(r.content))
    assert wb.sheetnames == ["Resumo", "Anúncios novos", "Denúncias nas contas", "Anatel",
                             "Respostas", "Saíram do ar", "Robô"]
    assert wb["Anatel"]["B2"].value == "53500.1/2026-17"
    resumo = {row[0]: row for row in wb["Resumo"].iter_rows(values_only=True) if row and row[0]}
    nosso = resumo["Anúncios novos — Nosso"]
    assert nosso[1:5] == (1, 0, 0, 0) and nosso[6] == 1
    assert resumo["Anatel (SEI): contas peticionadas"][1] == 1

    # dia futuro ou muito velho não existe
    assert (await client.get("/api/denuncia/relatorios/2030-01-01")).status_code == 404


async def test_relatorio_congela_e_lido_tira_das_ocorrencias(client, db, make_user, auth_as):
    from datetime import UTC, datetime

    from app.services.denuncia_relatorio import fechar_pendentes

    d = _ontem()
    await _dia_do_robo(client, d.isoformat())
    # o worker fecha ontem (cria a linha mesmo sem notícia do mini)
    assert await fechar_pendentes(db, datetime.now(UTC)) == [d]
    await db.commit()
    assert await fechar_pendentes(db, datetime.now(UTC)) == []
    # resposta que muda depois não mexe no dia que passou
    await client.post("/api/denuncia/sync/denuncias", json={"linhas": [
        {"id": 7, "anuncio_id": "V2", "canal": "Shopee", "criado_em": "2026-09-01 10:00:00",
         "resultado": "Anúncio removido", "resultado_em": f"{d.isoformat()} 23:59:00"},
    ]}, headers=H)
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    j = (await client.get(f"/api/denuncia/relatorios/{d.isoformat()}")).json()
    assert j["numeros"]["respostas"]["por_site"]["Shopee"]["sem_resposta"] == 1

    rel = (await client.get("/api/denuncia/robo")).json()["relatorios"]
    assert [(x["dia"], x["achou"], x["denunciou"], x["anatel"], x["removidos"]) for x in rel] == [
        (d.isoformat(), 2, 3, 1, 1)]
    assert (await client.post(f"/api/denuncia/relatorios/{d.isoformat()}/lido")).status_code == 403
    auth_as(await make_user(permissions={"denuncia": {"view": True, "edit": True}}))
    assert (await client.post(f"/api/denuncia/relatorios/{d.isoformat()}/lido")).status_code == 200
    assert (await client.get("/api/denuncia/robo")).json()["relatorios"] == []
    lista = (await client.get("/api/denuncia/relatorios")).json()
    assert lista["dias"][0]["dia"] == d.isoformat() and lista["dias"][0]["lido_por"]
    # hoje não fecha: sai ao vivo, parcial
    hoje = lista["hoje"]
    j = (await client.get(f"/api/denuncia/relatorios/{hoje}")).json()
    assert j["parcial"] is True and j["fechado_em"] is None
    assert (await client.post(f"/api/denuncia/relatorios/{hoje}/lido")).status_code == 404


def test_relatorio_anota_passos_ocorrencias_e_buraco():
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    from app.services.denuncia_relatorio import _ocorrencias, _passos, anotar
    from app.services.denuncia_robo import montar_painel

    br = ZoneInfo("America/Sao_Paulo")
    dia = date(2026, 10, 5)
    resumo = _resumo(
        _tarefa("anatel", "2026-10-05_06h", "concluida", inicio="2026-10-05T10:23:41-03:00",
                fim="2026-10-05T12:06:51-03:00", feito="concluido"),
        _tarefa("diversos", "2026-10-05_01h", "concluida", inicio="2026-10-05T01:00:20-03:00",
                fim="2026-10-05T03:00:41-03:00", feito="cedeu"),
        # começou ontem: fica no relatório de ontem
        _tarefa("diversos", "2026-10-04_21h", "concluida", inicio="2026-10-04T21:00:24-03:00",
                fim="2026-10-05T00:17:51-03:00", feito="erro", erro="perfil 50 em espera"),
        problemas={"estado": "erro", "detalhe": "", "o_que_fazer": "", "dados": {"lista": [
            {"quando": "2026-10-05 01:03", "tarefa": "Captcha do ML", "problema": "verificação",
             "pergunta": "resolver", "bloqueia": True},
            {"quando": "2026-10-05 02:45", "tarefa": "perfil 50 (recuperação automática)",
             "problema": "fechava ao abrir", "pergunta": "", "bloqueia": False},
            {"quando": "2026-10-05 02:47", "tarefa": "perfil 50 (recuperação automática)",
             "problema": "abriu depois", "pergunta": "", "bloqueia": False},
            {"quando": "2026-10-04 23:00", "tarefa": "de ontem", "problema": "x",
             "bloqueia": False},
        ]}},
    )
    t1 = datetime(2026, 10, 5, 8, 0, tzinfo=br)
    a = anotar({}, resumo, montar_painel(resumo, t1, t1), t1, dia)
    passos = _passos(a)
    assert [(p["nome"], p["situacao"]) for p in passos] == [
        ("Denúncias Diversos", "parou pra outro passo"), ("Denúncias Anatel", "feito")]
    assert passos[1]["minutos"] == 103
    ocs = _ocorrencias(a)
    assert ocs[0]["titulo"] == "Captcha do ML" and ocs[0]["tipo"] == "pessoa"
    rec = next(o for o in ocs if o["titulo"].startswith("perfil 50"))
    assert rec["vezes"] == 2
    assert "de ontem" not in [o["titulo"] for o in ocs]
    # o mini sumiu 40 min: vira buraco sem notícia; a 2ª olhada não duplica ocorrência
    t2 = datetime(2026, 10, 5, 8, 40, tzinfo=br)
    a2 = anotar(a, resumo, montar_painel(resumo, t2, t2), t2, dia)
    assert a2["sem_noticia"] == [
        {"de": "2026-10-05T08:00:00-03:00", "ate": "2026-10-05T08:40:00-03:00"}]
    assert len(a2["ocorrencias"]) == len(a["ocorrencias"])
    # ontem: só o passo que começou ontem
    ontem = anotar({}, resumo, {}, t2, date(2026, 10, 4), so_passos=True)
    assert [p["situacao"] for p in _passos(ontem)] == ["erro"] and "ocorrencias" not in ontem


async def test_relatorio_anotado_pelo_sync(client, db, make_user, auth_as):
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    from app.models import DenunciaRelatorio

    hoje = datetime.now(UTC).astimezone(ZoneInfo("America/Sao_Paulo"))
    j = hoje.strftime("%Y-%m-%d") + "_06h"
    resumo = _resumo(_tarefa("procura", j, "concluida", inicio=hoje.isoformat(timespec="seconds"),
                             feito="concluido"))
    assert (await client.post("/api/denuncia/sync/robo", json=resumo, headers=H)).status_code == 200
    row = await db.get(DenunciaRelatorio, hoje.date())
    assert row is not None and row.anotacoes["ultimo_contato"]
    assert [p["acao"] for p in row.anotacoes["passos"].values()] == ["procura"]
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    rel = (await client.get(f"/api/denuncia/relatorios/{hoje.date().isoformat()}")).json()
    assert rel["anotado"] is True and rel["passos"][0]["nome"] == "Procurar anúncios novos"


def test_painel_passo1_junta_as_tres_partes():
    """05/10 (Vinicius: "colocar tudo no passo 1"): e-mails, resultados da Shopee (perfil 50) e
    Anatel/SEI (Safari) são três ações no mini e uma linha só na aba Passos."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.services.denuncia_robo import montar_painel

    agora = datetime(2026, 10, 6, 6, 30, tzinfo=ZoneInfo("America/Sao_Paulo"))
    j = "2026-10-06_06h"
    resumo = _resumo(
        _tarefa("ciclo_emails", j, "concluida", inicio="2026-10-06T06:00:02-03:00",
                fim="2026-10-06T06:01:40-03:00"),
        _tarefa("conferencia_perfil50", j, "concluida", inicio="2026-10-06T06:00:05-03:00",
                fim="2026-10-06T06:12:00-03:00"),
        _tarefa("conferencia_safari", j, "rodando", inicio="2026-10-06T06:00:06-03:00",
                progresso="SEI 40/60"),
    )
    p = montar_painel(resumo, agora, agora)
    passos = {x["acao"]: x for x in p["passos"]}
    um = passos["ciclo_emails"]
    assert um["nome"] == "Conferência das respostas" and um["ordem"] == 1
    assert um["ultima"]["status"] == "rodando" and um["ultima"]["fim"] is None
    assert um["ultima"]["inicio"] == "2026-10-06T06:00:02-03:00"
    assert um["ultima"]["progresso"] == "e-mails ok · Shopee ok · Anatel/SEI rodando"
    # as partes não viram passos soltos
    assert "conferencia_safari" not in passos and "conferencia_perfil50" not in passos
    resumo2 = _resumo(
        _tarefa("ciclo_emails", j, "concluida", inicio="2026-10-06T06:00:02-03:00",
                fim="2026-10-06T06:01:40-03:00"),
        _tarefa("conferencia_safari", j, "erro", inicio="2026-10-06T06:00:06-03:00",
                fim="2026-10-06T06:20:00-03:00", erro="SEI sem código"),
    )
    um = {x["acao"]: x for x in montar_painel(resumo2, agora, agora)["passos"]}["ciclo_emails"]
    assert um["ultima"]["status"] == "erro" and um["ultima"]["erro"] == "Anatel/SEI: SEI sem código"
    assert um["ultima"]["fim"] == "2026-10-06T06:20:00-03:00"


async def test_relatorio_andamento_da_anatel(client, make_user, auth_as):
    """05/10: o relatório traz a situação de todos os processos do SEI e os que a Anatel mexeu no dia."""
    d = _ontem().isoformat()
    await client.post("/api/denuncia/sync/anuncios", json={"linhas": [
        _anuncio("S1", loja="loja_s1", grupo="GRUPO 2"), _anuncio("S2", loja="loja_s2", grupo="GRUPO 2"),
        _anuncio("S3", loja="loja_s3", grupo="GRUPO 2"),
    ]}, headers=H)
    r = await client.post("/api/denuncia/sync/denuncias", json={"linhas": [
        {"id": 1, "anuncio_id": "S1", "canal": "Anatel SEI", "sei_processo": "P-1", "data": "2026-09-24",
         "status_anatel": "Em tratamento", "status_anatel_area": "GR07FI2 - Fiscalização",
         "status_anatel_em": d},
        {"id": 2, "anuncio_id": "S1", "canal": "Anatel SEI", "sei_processo": "P-1", "data": "2026-09-24",
         "status_anatel": "Em tratamento", "status_anatel_em": d},
        {"id": 3, "anuncio_id": "S2", "canal": "Anatel SEI", "sei_processo": "P-2", "data": "2026-09-25",
         "status_anatel": "Recebida", "status_anatel_em": "2026-09-30"},
        {"id": 4, "anuncio_id": "S3", "canal": "Anatel SEI", "sei_processo": "P-3", "data": "2026-10-01"},
    ]}, headers=H)
    assert r.status_code == 200, r.text
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))
    an = (await client.get(f"/api/denuncia/relatorios/{d}")).json()["numeros"]["anatel"]
    assert an["situacao"] == {"Enviada": 1, "Recebida": 1, "Em tratamento": 1,
                              "Respondida — analisar": 0, "Exigência": 0}
    assert an["movimentos"] == [{"processo": "P-1", "situacao": "Em tratamento",
                                 "area": "GR07FI2 - Fiscalização", "loja": "loja_s1", "site": "Shopee"}]


# ───────────────────────────────── prints que foram à Anatel (07/10/2026)


async def test_prints_do_processo_sei_mostra_original_e_pdf(client, make_user, auth_as):
    await client.post("/api/denuncia/sync/anuncios", json={"linhas": [_anuncio("B1", titulo="Oukitel WP60"), _anuncio("B2")]}, headers=H)
    await client.post(
        "/api/denuncia/sync/denuncias",
        json={"linhas": [
            {"id": 51, "anuncio_id": "B1", "canal": "Anatel SEI", "protocolo": "53500.1/2026-1", "data": "2026-10-05",
             "sei_peticionado_em": "2026-10-05T10:00:00"},
            {"id": 52, "anuncio_id": "B2", "canal": "Anatel SEI", "protocolo": "53500.1/2026-1", "data": "2026-10-05",
             "sei_peticionado_em": "2026-10-05T10:00:00"},
        ]},
        headers=H,
    )
    linhas = [
        # B1: print bom de antes da petição + um mais novo, de DEPOIS (não foi o anexado) + o PDF que foi ao SEI
        {"id": 60, "anuncio_id": "B1", "tipo": "Captura no ato", "nome_original": "B1_20261004_120000.png", "enviado_em": "2026-10-04 12:00:00"},
        {"id": 61, "anuncio_id": "B1", "tipo": "Captura no ato", "nome_original": "B1_20261006_120000.png", "enviado_em": "2026-10-06 12:00:00"},
        {"id": 62, "anuncio_id": "B1", "tipo": "Captura no ato", "nome_original": "1_captura_B1.pdf", "enviado_em": "2026-10-05 10:01:00",
         "obs": "Captura enviada à Anatel (SEI) — processo 53500.1/2026-1 (denúncia por loja)"},
        # B2: o print anexado era a tela de captcha (remarcado inválido em 07/10)
        {"id": 63, "anuncio_id": "B2", "tipo": "Captura inválida (tela de verificação)", "nome_original": "B2_20261005_090000.png",
         "enviado_em": "2026-10-05 09:00:00"},
        {"id": 64, "anuncio_id": "B2", "tipo": "Captura no ato", "nome_original": "B2_20261005_090000.html", "enviado_em": "2026-10-05 09:00:00"},
    ]
    assert (await client.post("/api/denuncia/sync/provas", json={"linhas": linhas}, headers=H)).status_code == 200
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))

    r = await client.get("/api/denuncia/anatel/prints", params={"protocolo": "53500.1/2026-1"})
    assert r.status_code == 200, r.text
    j = r.json()
    por = {x["anuncio_id"]: x for x in j["itens"]}
    assert j["data"] == "2026-10-05 10:00:00"
    assert por["B1"]["print"]["id"] == 60 and por["B1"]["pdf"]["id"] == 62 and por["B1"]["invalido"] is None
    assert por["B1"]["titulo"] == "Oukitel WP60"
    assert por["B2"]["print"]["id"] == 63 and por["B2"]["invalido"] == "Captura inválida (tela de verificação)"
    assert por["B2"]["pdf"] is None
    assert por["B1"]["conserto"] is None and por["B2"]["conserto"] is None
    # 07/10: conserto por intercorrente — print novo (depois da petição) + o PDF juntado no mesmo processo
    conserto = [
        {"id": 65, "anuncio_id": "B2", "tipo": "Captura no ato", "nome_original": "B2_20261007_110000.png", "enviado_em": "2026-10-07 11:00:00"},
        {"id": 66, "anuncio_id": "B2", "tipo": "Captura no ato", "nome_original": "1_captura_B2.pdf", "enviado_em": "2026-10-07 11:30:00",
         "obs": "Captura enviada à Anatel (SEI, intercorrente) — processo 53500.1/2026-1 — substitui a captura com a tela de verificação · recibo 16406634"},
    ]
    assert (await client.post("/api/denuncia/sync/provas", json={"linhas": conserto}, headers=H)).status_code == 200
    por = {x["anuncio_id"]: x for x in (await client.get("/api/denuncia/anatel/prints", params={"protocolo": "53500.1/2026-1"})).json()["itens"]}
    assert por["B2"]["print"]["id"] == 63 and por["B2"]["pdf"] is None
    assert por["B2"]["conserto"]["pdf"]["id"] == 66 and por["B2"]["conserto"]["print"]["id"] == 65
    assert por["B2"]["conserto"]["em"] == "2026-10-07 11:30:00"
    assert por["B1"]["pdf"]["id"] == 62 and por["B1"]["conserto"] is None
    assert (await client.get("/api/denuncia/anatel/prints", params={"protocolo": "nada"})).status_code == 404


# ───────────────────────────────── respostas da Anatel (07/10/2026)


async def test_respostas_da_anatel_lista_texto_anuncios_e_o_que_fizemos(client, make_user, auth_as):
    await client.post("/api/denuncia/sync/anuncios", json={"linhas": [
        _anuncio("R1", titulo="Oukitel G5", loja="morcego_cell", verificado_em="2026-10-07 03:03:54"),
        _anuncio("R2", titulo="Oukitel WP58", loja="morcego_cell"),
        _anuncio("R3", titulo="Hotwav A17", loja="outra", situacao="removido"),
    ]}, headers=H)
    resposta = "Prezado(a) Senhor(a) A URL apresentada na denúncia de Vossa Senhoria é inexistente no sítio eletrônico da plataforma de marketplace Shopee."
    await client.post("/api/denuncia/sync/denuncias", json={"linhas": [
        # Anatel Consumidor respondida — pede ação; o mesmo anúncio também está num processo do SEI
        {"id": 49, "anuncio_id": "R1", "canal": "Anatel", "protocolo": "202609144379840", "data": "2026-09-14",
         "status_anatel": "Respondida — analisar", "status_anatel_em": "2026-09-29", "status_anatel_area": "GR07FI2",
         "resposta_anatel": resposta, "anatel_lido_em": "2026-10-07 12:17:17"},
        {"id": 919, "anuncio_id": "R1", "canal": "Anatel SEI", "protocolo": "53500.141784/2026-06", "data": "2026-09-25",
         "status_anatel": "Em tratamento", "status_anatel_em": "2026-10-02"},
        # já tratada (reaberta): não pede ação, só aparece com todas=1
        {"id": 50, "anuncio_id": "R2", "canal": "Anatel", "protocolo": "202609144373915", "data": "2026-09-14",
         "status_anatel": "Em tratamento", "status_anatel_em": "2026-10-07", "resposta_anatel": resposta,
         "obs": "denúncia enviada pelo portal · 07/10/2026: reaberta no Anatel Consumidor — Shopee exige login; capturas no SEI 53500.141784/2026-06"},
        # SEI pedindo complemento
        {"id": 930, "anuncio_id": "R3", "canal": "Anatel SEI", "protocolo": "53500.999999/2026-01", "data": "2026-10-01",
         "status_anatel": "Exigência", "status_anatel_em": "2026-10-06", "resposta_anatel": "Apresente a procuração."},
        # teste não entra
        {"id": 931, "anuncio_id": "R3", "canal": "Anatel SEI", "protocolo": "53500.888888/2026-01", "data": "2026-10-01",
         "status_anatel": "Exigência", "status_anatel_em": "2026-10-06", "teste": 1},
    ]}, headers=H)
    auth_as(await make_user(permissions={"denuncia": {"view": True}}))

    r = await client.get("/api/denuncia/anatel/respostas")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["total"] == 2 and j["pede_acao"] == 2
    assert [x["protocolo"] for x in j["itens"]] == ["53500.999999/2026-01", "202609144379840"]   # mais nova primeiro
    c = j["itens"][1]
    assert c["canal"] == "Anatel Consumidor" and c["texto"] == resposta and c["respondida_em"] == "2026-09-29"
    assert c["processo_sei"] == ["53500.141784/2026-06"] and c["acoes"] == []
    assert c["anuncios"][0] == {"id": "R1", "titulo": "Oukitel G5", "loja": "morcego_cell", "marketplace": "Shopee",
                                "situacao": "ativo", "verificado_em": "2026-10-07 03:03:54"}
    assert j["itens"][0]["situacao"] == "Exigência" and j["itens"][0]["anuncios"][0]["situacao"] == "removido"

    j = (await client.get("/api/denuncia/anatel/respostas", params={"todas": 1})).json()
    assert j["total"] == 3 and j["pede_acao"] == 2
    t = j["itens"][-1]
    assert t["protocolo"] == "202609144373915" and t["pede_acao"] is False
    # o clique na coluna Anatel do painel busca pelo protocolo / anúncio / loja — entre todas
    j = (await client.get("/api/denuncia/anatel/respostas", params={"q": "202609144373915"})).json()
    assert [x["protocolo"] for x in j["itens"]] == ["202609144373915"]
    j = (await client.get("/api/denuncia/anatel/respostas", params={"q": "morcego"})).json()
    assert {x["protocolo"] for x in j["itens"]} == {"202609144379840", "202609144373915"}
    assert (await client.get("/api/denuncia/anatel/respostas", params={"q": "R3"})).json()["total"] == 1
    assert t["acoes"] == ["07/10/2026: reaberta no Anatel Consumidor — Shopee exige login; capturas no SEI 53500.141784/2026-06"]
