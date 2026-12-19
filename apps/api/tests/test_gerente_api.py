"""A API toda do DaVinci para o Gerentão (Eduardo, 15/12/2026: "pode liberar ela toda").

O que estas travas protegem: só o gerente cadastrado com `api_toda` entra nas rotas de pessoa;
senha, acesso e pagamento ficam fechados; nenhuma gravação passa sem o aviso, o código daquela ação
exata e o motivo; e o que ele faz fica no Histórico com o nome dele."""

from __future__ import annotations

import hashlib
import importlib
import pkgutil
import re
from datetime import UTC, datetime
from urllib.parse import quote
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import GerenteAgente, HistoricoEvento, Segment, User, UserRole, UserStatus
from app.security.jwt import issue_session_token
from app.services import gerente_api, gerente_regras
from tests import financeiro_categoria_apoio as cat_apoio

SENHA = "t" * 64
MOTIVO = "O Eduardo pediu no chat de hoje"


def _digital(senha: str) -> str:
    return hashlib.sha256(senha.encode()).hexdigest()


class _RedisDeMentira:
    def __init__(self):
        self.usados: set[str] = set()

    async def set(self, chave, _valor, ex=None, nx=False):
        assert ex and nx
        if chave in self.usados:
            return None
        self.usados.add(chave)
        return True


@pytest.fixture
def redis_falso(monkeypatch):
    import app.redis_client as rc

    falso = _RedisDeMentira()
    monkeypatch.setattr(rc, "redis", falso)
    return falso


@pytest.fixture
async def gerentao(db, redis_falso):
    g = GerenteAgente(
        id=uuid4(),
        nome="Gerentão",
        areas=["vendas"],
        token_hash=_digital(SENHA),
        api_toda=True,
        last_used_at=datetime.now(UTC),
    )
    u = gerente_api.usuario_do_gerente(g)
    db.add(u)
    await db.flush()
    g.user_id = u.id
    db.add(g)
    await db.commit()
    return g


def _h(**mais) -> dict[str, str]:
    return {"X-Gerente-Token": SENHA, **mais}


async def _gravar(client, metodo, url, motivo=MOTIVO, **kw):
    """As duas chamadas: o aviso e a gravação confirmada."""
    aviso = await client.request(metodo, url, headers=_h(), **kw)
    assert aviso.status_code == 428, aviso.text
    codigo = aviso.json()["detail"]["confirmacao"]
    return await client.request(
        metodo,
        url,
        headers=_h(**{"X-Gerente-Confirma": codigo, "X-Gerente-Motivo": quote(motivo)}),
        **kw,
    )


# ================================================================ quem entra


async def test_le_as_rotas_de_pessoa_como_administrador(client, gerentao):
    r = await client.get("/api/users", headers=_h())
    assert r.status_code == 200, r.text
    assert (await client.get("/api/users")).status_code == 401  # sem senha, como sempre


async def test_so_o_de_api_toda_entra_e_o_de_area_continua_so_lendo(client, db, gerentao):
    db.add(GerenteAgente(nome="Pedidos", areas=["pedidos"], token_hash=_digital("p" * 64)))
    await db.commit()
    h = {"X-Gerente-Token": "p" * 64}
    r = await client.get("/api/users", headers=h)
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "so_leitura_das_areas")
    assert (await client.get("/api/gerente-agente/eu", headers=h)).json()["api_toda"] is False
    assert (await client.get("/api/gerente-agente/eu", headers=_h())).json()["api_toda"] is True


async def test_senha_errada_revogada_ou_usuario_cortado_nao_entra(client, db, gerentao):
    assert (await client.get("/api/users", headers={"X-Gerente-Token": "x"})).status_code == 401
    assert (await client.get("/api/users", headers={"X-Gerente-Token": ""})).status_code == 401
    u = await db.get(User, gerentao.user_id)
    u.status = UserStatus.SUSPENDED
    await db.commit()
    assert (await client.get("/api/users", headers=_h())).status_code == 401
    # suspender o usuário dele corta tudo, também a porta de leitura
    assert (await client.get("/api/gerente-agente/eu", headers=_h())).status_code == 401
    u.status = UserStatus.ACTIVE
    gerentao.revoked_at = datetime.now(UTC)
    await db.commit()
    assert (await client.get("/api/users", headers=_h())).status_code == 401


async def test_senha_errada_nao_cai_no_cookie_de_quem_esta_logado(client, make_user, gerentao):
    adm = await make_user(email="dono@x.com", role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    token, _exp, _jti = issue_session_token(sub=adm.open_id, role="admin")
    cookies = {get_settings().cookie_name: token}
    assert (await client.get("/api/users", cookies=cookies)).status_code == 200
    r = await client.get("/api/users", cookies=cookies, headers={"X-Gerente-Token": "x"})
    assert r.status_code == 401


async def test_o_usuario_do_gerente_nao_entra_pela_tela(client, db, gerentao):
    u = await db.get(User, gerentao.user_id)
    token, _exp, _jti = issue_session_token(sub=u.open_id, role="admin")
    client.cookies.clear()
    r = await client.get("/api/users", cookies={get_settings().cookie_name: token})
    assert r.status_code == 401


# ================================================================ o aviso antes de gravar


async def test_gravar_avisa_primeiro_e_so_grava_confirmado(client, db, gerentao):
    corpo = {"name": "segmento da IA"}
    r = await client.post("/api/segments", headers=_h(), json=corpo)
    d = r.json()["detail"]
    assert (r.status_code, d["code"], d["acao"]) == (428, "confirme_antes", "POST /api/segments")
    assert gerente_regras.GERAIS[0] in d["cuidados"]
    assert (await db.execute(select(Segment).where(Segment.name == corpo["name"]))).first() is None

    h = _h(**{"X-Gerente-Confirma": d["confirmacao"]})
    r = await client.post("/api/segments", headers=h, json=corpo)
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "motivo_obrigatorio")

    h["X-Gerente-Motivo"] = quote(MOTIVO)
    r = await client.post("/api/segments", headers=h, json=corpo)
    assert r.status_code in (200, 201), r.text
    # o mesmo código não grava de novo
    r = await client.post("/api/segments", headers=h, json=corpo)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "confirmacao_usada")


async def test_o_codigo_so_vale_para_a_mesma_acao(client, gerentao, monkeypatch):
    r = await client.post("/api/segments", headers=_h(), json={"name": "um"})
    h = _h(
        **{
            "X-Gerente-Confirma": r.json()["detail"]["confirmacao"],
            "X-Gerente-Motivo": quote(MOTIVO),
        }
    )
    for url, corpo in (("/api/segments", {"name": "dois"}), ("/api/segments?x=1", {"name": "um"})):
        r = await client.post(url, headers=h, json=corpo)
        assert (r.status_code, r.json()["detail"]["code"]) == (428, "confirmacao_nao_vale"), url
    agora = gerente_api.time.time
    monkeypatch.setattr(gerente_api.time, "time", lambda: agora() + gerente_api.VALE_SEGUNDOS + 5)
    r = await client.post("/api/segments", headers=h, json={"name": "um"})
    assert r.json()["detail"]["code"] == "confirmacao_nao_vale"


async def test_zero_na_frente_do_codigo_nao_grava_de_novo(client, db, gerentao):
    corpo = {"name": "uma vez só"}
    r = await client.post("/api/segments", headers=_h(), json=corpo)
    codigo = r.json()["detail"]["confirmacao"]
    respostas = []
    for escrito in (codigo, "0" + codigo, "00" + codigo, codigo.upper(), codigo):
        h = _h(**{"X-Gerente-Confirma": escrito, "X-Gerente-Motivo": quote(MOTIVO)})
        respostas.append((await client.post("/api/segments", headers=h, json=corpo)).status_code)
    assert respostas == [201, 428, 428, 428 if codigo != codigo.upper() else 409, 409]


async def test_formularios_diferentes_nao_dividem_o_codigo(client, gerentao):
    r = await client.post(
        "/api/segments", headers=_h(), files=[("obs", (None, "oi\0\0valor\00010"))]
    )
    h = _h(
        **{
            "X-Gerente-Confirma": r.json()["detail"]["confirmacao"],
            "X-Gerente-Motivo": quote(MOTIVO),
        }
    )
    r = await client.post(
        "/api/segments", headers=h, files=[("obs", (None, "oi")), ("valor", (None, "10"))]
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (428, "confirmacao_nao_vale")


async def test_codigo_torto_nao_derruba(client, gerentao):
    for codigo in ("x", ".", "1.", "9" * 400 + ".a", "²." + "a" * 32, "-1.a"):
        h = _h(**{"X-Gerente-Confirma": codigo.encode("utf-8")})
        r = await client.post("/api/segments", headers=h, json={"name": "um"})
        assert r.status_code == 428, codigo[:20]


async def test_sem_redis_nao_grava(client, gerentao, monkeypatch):
    import app.redis_client as rc

    class _Fora:
        async def set(self, *_a, **_k):
            raise ConnectionError

    monkeypatch.setattr(rc, "redis", _Fora())
    r = await _gravar(client, "POST", "/api/segments", json={"name": "um"})
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "sem_conferencia_agora")


async def test_fica_no_historico_com_o_nome_e_o_motivo(client, db, gerentao):
    r = await _gravar(client, "POST", "/api/segments", json={"name": "da IA"})
    assert r.status_code in (200, 201), r.text
    r = await _gravar(client, "DELETE", f"/api/segments/{uuid4()}")  # não existe: também fica
    assert r.status_code == 404, r.text
    eventos = (
        (await db.execute(select(HistoricoEvento).order_by(HistoricoEvento.id))).scalars().all()
    )
    assert [(e.ator_nome, e.via, e.metodo) for e in eventos] == [
        ("Gerentão", "gerente", "POST"),
        ("Gerentão", "gerente", "DELETE"),
    ]
    assert all(e.corpo["_motivo_do_gerente"] == MOTIVO for e in eventos)


@pytest.mark.parametrize("rota", sorted(gerente_regras.LEITURAS_QUE_GRAVAM))
async def test_leitura_que_grava_pede_o_codigo_e_fica_no_historico(client, db, gerentao, rota):
    url = re.sub(r"\{dia\}", "2026-12-10", rota.split(" ", 1)[1])
    url = re.sub(r"\{[^}]+\}", "999999", url)
    if rota.startswith("GET /api/nfse/"):  # a segunda senha vem antes do aviso
        assert (await client.get(url, headers=_h())).json()["detail"]["code"] == "nfse_locked"
        return
    if rota == "GET /api/margens/marketplace/lookup":  # tem o teste dela, logo abaixo
        return
    r = await _gravar(client, "GET", url)
    ev = (await db.execute(select(HistoricoEvento))).scalars().all()
    assert [(e.via, e.status, e.corpo["_motivo_do_gerente"]) for e in ev] == [
        ("gerente", r.status_code, MOTIVO)
    ]


async def test_o_que_a_tela_dispara_sozinha_tambem_fica_quando_e_o_gerente(client, db, gerentao):
    await _gravar(client, "POST", "/api/anuncios/vincular-ao-abrir", json={})
    ev = (await db.execute(select(HistoricoEvento))).scalars().all()
    assert [(e.via, e.corpo["_motivo_do_gerente"]) for e in ev] == [("gerente", MOTIVO)]


async def test_etiqueta_sem_carimbar_e_so_leitura(client, gerentao):
    url = "/api/estoque/pedidos/999999/etiqueta"
    assert (await client.get(url, headers=_h())).status_code == 428
    for torto in ("carimbar=true", "carimbar=false&carimbar=true", "carimbar=False", "x=false"):
        assert (await client.get(f"{url}?{torto}", headers=_h())).status_code == 428, torto
    assert (await client.get(f"{url}?carimbar=false", headers=_h())).status_code == 404


async def test_margem_so_pede_o_codigo_para_refazer_os_numeros(client, gerentao):
    """Sem o filtro é leitura; aqui vai só a regra, porque a rota lê tabela que o teste não tem."""
    caminho = "/api/margens/marketplace/lookup"
    for leitura in ([], [("force_refresh", "false")]):
        assert gerente_regras.so_consulta("GET", caminho, [("pedido", "1"), *leitura]), leitura
    for refaz in ("true", "1", "yes", "True", "false&force_refresh=true"):
        r = await client.get(f"{caminho}?pedido=1&force_refresh={refaz}", headers=_h())
        assert r.status_code == 428, (refaz, r.text)


# ================================================================ só do Eduardo


async def test_conta_lancada_nao_troca_de_valor_nem_de_quem_recebe(client, gerentao):
    url = f"/api/financeiro/contas/pagar/{uuid4()}"
    for campo, valor in (("valor", "9999.00"), ("agente_id", str(uuid4()))):
        r = await client.patch(url, headers=_h(), json={campo: valor})
        assert (r.status_code, r.json()["detail"]["campo"]) == (403, campo), r.text
    r = await client.patch(url, headers=_h(), json={"vencimento": "2026-12-20"})
    assert r.status_code == 428, r.text
    # para lançar uma conta nova os dois são do corpo dela
    r = await client.post("/api/financeiro/contas/pagar", headers=_h(), json={"valor": "10.00"})
    assert r.status_code == 428, r.text


async def test_nao_le_pix_nem_conta_de_banco(client, db, make_user, gerentao):
    cadastro = {
        "nome": "Fornecedor B",
        "tipo_pessoa": "PJ",
        "documento": "11222333000181",
        "forma_pagamento": "pix",
        "chave_pix": "pix@fornecedor.com",
    }
    adm = await make_user(email="dono@x.com", role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    token, _exp, _jti = issue_session_token(sub=adm.open_id, role="admin")
    cookies = {get_settings().cookie_name: token}
    url = "/api/financeiro/agentes/fornecedor"
    assert (await client.post(url, json=cadastro, cookies=cookies)).status_code == 201
    assert (await client.get(url, cookies=cookies)).json()[0]["chave_pix"] == "pix@fornecedor.com"
    client.cookies.clear()
    (visto,) = (await client.get(url, headers=_h())).json()
    assert (visto["nome"], visto["chave_pix"]) == ("fornecedor b", None)
    assert visto["com_dados_de_pagamento"] is True

    # a Contas a pagar mostra como pagar (15/12/2026): o dono vê o PIX, a IA não
    pagar = "/api/financeiro/contas/pagar"
    # M-1102: a conta incluída à mão pede Empresa e Categoria; M-1120: e o Centro de custo.
    from sqlalchemy import delete

    from app.models import Company
    from app.models.centro_custo import CentroCusto
    from app.models.financeiro_contas import FinanceiroCategoria

    await db.execute(delete(FinanceiroCategoria).where(FinanceiroCategoria.nome == "Teste IA"))
    empresa = Company(razao_social="EMPRESA TESTE LTDA", apelido=f"ia-{uuid4().hex[:6]}")
    categoria = FinanceiroCategoria(nome="Teste IA", tipo_id=await cat_apoio.tipo_id(db, "despesa"))
    centro = CentroCusto(nome=f"Centro IA {uuid4().hex[:6]}")
    db.add_all([empresa, categoria, centro])
    await db.commit()
    conta = {
        "observacao": "Peça",
        "vencimento": "2026-12-20",
        "valor": "10.00",
        "company_id": str(empresa.id),
        "categoria_id": str(categoria.id),
        "centro_custo_id": str(centro.id),
    }
    r = await client.post(pagar, json={**conta, "agente_id": visto["id"]}, cookies=cookies)
    assert r.status_code == 201, r.text
    assert (await client.get(pagar, cookies=cookies)).json()[0]["pagamento"]["chave_pix"]
    client.cookies.clear()
    (linha,) = (await client.get(pagar, headers=_h())).json()
    assert (linha["observacao"], linha["pagamento"]) == ("Peça", None)

    from app.services.atendimento import reembolso_conversa

    ia = await db.get(User, gerentao.user_id)
    assert (reembolso_conversa._ve_pix(adm), reembolso_conversa._ve_pix(ia)) == (True, False)


async def test_entra_nas_rotas_de_pedidos_e_nao_no_erp_em_si(client, gerentao):
    for url in ("/api/pedidos-venda/reembolsos", "/api/pedidos-venda/melhor-envio"):
        assert (await client.get(url, headers=_h())).status_code == 200, url
    for portao in ("authorize", "authorize-tela"):
        r = await client.get(f"/api/erp-gate/{portao}", headers=_h())
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "erp_so_pessoa")


async def test_a_ia_nao_conta_como_administrador_que_sobra(client, make_user, gerentao):
    adm = await make_user(email="dono@x.com", role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    token, _exp, _jti = issue_session_token(sub=adm.open_id, role="admin")
    r = await client.patch(
        f"/api/users/{adm.id}",
        json={"status": "suspended"},
        cookies={get_settings().cookie_name: token},
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "last_admin"), r.text


async def test_campo_de_senha_ou_de_banco_e_recusado_em_qualquer_rota(client, gerentao):
    async def _codigo(**kw):
        r = await client.post("/api/segments", headers=_h(), **kw)
        return r.status_code, r.json()["detail"]["code"], r.json()["detail"].get("campo")

    for corpo, campo in (
        ({"name": "x", "password": "y"}, "password"),
        ({"name": "x", "itens": [{"a": {"senha": None}}]}, "senha"),
        ({"pagamento": {"chave_pix": ""}}, "chave_pix"),
        ({"pagamento": {"banco": "001", "conta": "1"}}, "conta"),
    ):
        assert await _codigo(json=corpo) == (403, "campo_so_do_eduardo", campo), corpo
    assert (await _codigo(content=b'{"password": "y"}'))[2] == "password"  # sem content-type
    assert (await _codigo(data={"pin": "123456"}))[2] == "pin"
    assert (await _codigo(params={"access_token": "z"}, json={}))[2] == "access_token"
    r = await client.patch(
        f"/api/financeiro/agentes/fornecedor/{uuid4()}", headers=_h(), json={"conta": "1"}
    )
    assert (r.status_code, r.json()["detail"]["campo"]) == (403, "conta")
    # fora do financeiro, "conta" sozinha é a conta da loja, não a do banco
    assert (await _codigo(json={"name": "x", "conta": "kia"}))[1] == "confirme_antes"


MARKETING = tuple(f"{m} /api/marketing/" for m in ("GET", "POST", "PUT", "PATCH", "DELETE"))


@pytest.mark.parametrize("rota", sorted(gerente_regras.BLOQUEADAS))
async def test_rota_so_do_eduardo_responde_403(client, gerentao, rota):
    metodo, caminho = rota.split(" ", 1)
    url = re.sub(r"\{[^}]+\}", str(uuid4()), caminho)
    r = await client.request(metodo, url, headers=_h())
    if rota.startswith(MARKETING):
        # fora do ar no teste (ENABLE_MARKETING), mas a tabela já decide
        assert gerente_regras.bloqueio(metodo, url)
        return
    codigo = r.json()["detail"]["code"]
    # Empresas e Emissão de Serviço pedem a segunda senha antes do login
    assert codigo == "so_o_eduardo" or (r.status_code, codigo[-7:]) == (401, "_locked"), r.text
    # com a barra no fim, ou o mesmo 403, ou o desvio para o endereço sem ela
    assert (await client.request(metodo, url + "/", headers=_h())).status_code in (307, 403, 404)


async def test_endereco_com_quebra_de_linha_nao_passa_da_trava(client, gerentao):
    r = await client.post(f"/api/users/{uuid4()}/password%0A", headers=_h(), json={})
    assert r.status_code in (400, 403, 404), r.text


# ================================================================ as tabelas e a API de verdade


def _rotas_de_pessoa() -> dict[str, str]:
    """{"POST /api/x/{id}": nome da função} de toda rota que passa pelo login de pessoa, com as do
    Marketing, que o `main` só monta com ENABLE_MARKETING (ligado em produção)."""
    from fastapi.routing import APIRoute

    from app import routers
    from app.main import app

    marketing = [
        modulo.router
        for m in pkgutil.iter_modules(routers.__path__)
        if m.name.startswith(("marketing", "portal"))
        and hasattr(modulo := importlib.import_module(f"app.routers.{m.name}"), "router")
    ]

    def _todas(rotas):
        for r in rotas:
            if isinstance(r, APIRoute):
                yield r
            elif hasattr(r, "original_router"):  # o FastAPI novo guarda o roteador incluído
                yield from _todas(r.original_router.routes)

    def _usa_login(dep) -> bool:
        return any(
            getattr(d.call, "__name__", "") == "get_current_user" or _usa_login(d)
            for d in dep.dependencies
        )

    return {
        f"{m} {r.path}": r.endpoint.__name__
        for r in _todas([*app.routes, *(r for m in marketing for r in m.routes)])
        if _usa_login(r.dependant)
        for m in r.methods
    }


def test_toda_rota_das_tabelas_existe():
    rotas = _rotas_de_pessoa()
    assert len(rotas) > 1000
    escritas = {
        *gerente_regras.BLOQUEADAS,
        *gerente_regras.CUIDADOS,
        *gerente_regras.LEITURAS_QUE_GRAVAM,
        *gerente_regras.CONFERIDAS,
    }
    assert sorted(escritas - set(rotas)) == []
    assert not set(gerente_regras.BLOQUEADAS) & set(gerente_regras.CUIDADOS)
    assert not set(gerente_regras.BLOQUEADAS) & gerente_regras.CONFERIDAS
    # o que "só consulta" não pode ter sido dado como perigoso em outra tabela
    for tabela in (gerente_regras.BLOQUEADAS, gerente_regras.CUIDADOS):
        assert not set(tabela) & gerente_regras.SO_CONSULTA
    assert not gerente_regras.LEITURAS_QUE_GRAVAM & gerente_regras.SO_CONSULTA


def test_a_mesma_funcao_em_duas_rotas_tem_o_mesmo_cuidado():
    """O POST e o PATCH do estoque virtual são a mesma função: um com aviso e o outro sem, e o
    agente aprende o caminho sem aviso."""
    grupos: dict[str, set[str]] = {}
    for rota, funcao in _rotas_de_pessoa().items():
        metodo, caminho = rota.split(" ", 1)
        if metodo not in gerente_api.LEITURA:
            grupos.setdefault(f"{caminho} {funcao}", set()).add(rota)
    # O App Uranyx passa tudo por uma função só: ali cada método (criar, trocar, apagar)
    # é outra coisa.
    grupos = {k: g for k, g in grupos.items() if "/{resto:path} " not in k}
    for gemeas in (g for g in grupos.values() if len(g) > 1):
        tipos = {
            "fechada" if r in gerente_regras.BLOQUEADAS else gerente_regras.CUIDADOS.get(r)
            for r in gemeas
        }
        assert len(tipos) == 1, sorted(gemeas)


def test_nenhum_aviso_manda_pedir_o_ok_do_dono():
    """Pedido escrito no chat já é o OK (Eduardo, 15/12/2026): o aviso é para o agente conferir. Um
    "mostre ao dono" no meio dele faria o agente parar e perguntar."""
    pede = re.compile(
        r"ao dono|com o dono|pe[çc]a o sim|sim do (dono|eduardo)|aprovado pel|ok d(o|ele)\b", re.I
    )
    textos = [aviso for _tipo, aviso in gerente_regras.CUIDADOS.values()]
    textos += [*gerente_regras.CUIDADO_DO_TIPO.values(), *gerente_regras.GERAIS]
    assert [t for t in textos if pede.search(t)] == []
    assert any("já é o OK" in t for t in gerente_regras.GERAIS)


SUSPEITA = re.compile(
    r"senha|password|login|credencia|token|secret|segredo|api.?key|chave|unlock|certificate"
    r"|permiss|acesso|/grupos|conector|/users|proxy|cookie|totp|pin\b|comprar|checkout|pagar"
    r"|refund|carteira|recarga",
    re.I,
)


def test_rota_nova_com_cara_de_senha_acesso_ou_pagamento_precisa_de_decisao():
    """Falhou aqui? A rota nova é só do Eduardo (BLOQUEADAS), tem aviso próprio (CUIDADOS) ou foi
    olhada e é comum (CONFERIDAS)."""
    sem_decisao = [
        f"{rota} ({funcao})"
        for rota, funcao in sorted(_rotas_de_pessoa().items())
        if SUSPEITA.search(f"{rota} {funcao}")
        and rota not in gerente_regras.BLOQUEADAS
        and rota not in gerente_regras.CUIDADOS
        and rota not in gerente_regras.CONFERIDAS
    ]
    assert sem_decisao == []


# ================================================================ o cadastro


async def _admin(make_user):
    adm = await make_user(email="dono@x.com", role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    token, _exp, _jti = issue_session_token(sub=adm.open_id, role="admin")
    return {get_settings().cookie_name: token}


async def test_cadastrar_com_api_toda_cria_o_usuario_e_revogar_suspende(
    client, db, make_user, redis_falso
):
    cookies = await _admin(make_user)
    corpo = {"nome": "Gerentão", "areas": ["vendas"], "digital": _digital(SENHA), "api_toda": True}
    r = await client.post("/api/gerentes-openbot", json=corpo, cookies=cookies)
    assert r.status_code == 201, r.text
    assert r.json()["api_toda"] is True
    client.cookies.clear()
    assert (await client.get("/api/users", headers=_h())).status_code == 200
    u = (await db.execute(select(User).where(User.open_id.like("gerente:%")))).scalar_one()
    assert (u.name, u.role, u.password_hash) == ("Gerentão", UserRole.ADMIN, None)
    assert u.email.endswith(f"@{gerente_api.DOMINIO}")

    url = f"/api/gerentes-openbot/{r.json()['id']}"
    assert (await client.delete(url, cookies=cookies)).status_code == 204
    client.cookies.clear()
    assert (await client.get("/api/users", headers=_h())).status_code == 401
    await db.refresh(u)
    assert u.status == UserStatus.SUSPENDED and u.disabled_at is not None
    # o nome volta a valer, com senha nova e o mesmo usuário (o nome não repete em Usuários, M-950)
    nova = "n" * 64
    r = await client.post(
        "/api/gerentes-openbot", json={**corpo, "digital": _digital(nova)}, cookies=cookies
    )
    assert r.status_code == 201, r.text
    client.cookies.clear()
    assert (
        await client.get("/api/users", headers=_h(**{"X-Gerente-Token": nova}))
    ).status_code == 200
    assert (await client.get("/api/users", headers=_h())).status_code == 401  # a cortada não volta
    await db.refresh(u)
    assert (u.status, u.disabled_at) == (UserStatus.ACTIVE, None)
    assert len((await db.execute(select(User).where(User.open_id.like("gerente:%")))).all()) == 1


async def test_senha_de_quem_foi_so_desabilitado_nao_volta_com_outro_cadastro(
    client, db, make_user, gerentao
):
    """Cortado em Cadastros › Usuários, sem revogar: com o usuário de volta, a senha antiga abriria
    tudo de novo."""
    cookies = await _admin(make_user)
    u = await db.get(User, gerentao.user_id)
    u.name, u.status, u.disabled_at = "Gerente Loja", UserStatus.SUSPENDED, datetime.now(UTC)
    await db.commit()
    corpo = {"areas": ["vendas"], "digital": _digital("n" * 64), "api_toda": True}
    r = await client.post(
        "/api/gerentes-openbot", json={**corpo, "nome": "Gerente  Loja"}, cookies=cookies
    )
    assert (r.status_code, r.json()["detail"]) == (409, {"code": "nome_repetido"})
    client.cookies.clear()
    assert (await client.get("/api/users", headers=_h())).status_code == 401
    # O espaço a mais no meio não faz outro nome: o ativo continua único.
    r = await client.post(
        "/api/gerentes-openbot", json={**corpo, "nome": " gerentão  "}, cookies=cookies
    )
    assert (r.status_code, r.json()["detail"]) == (409, {"code": "nome_repetido"})


@pytest.mark.parametrize("desabilitada", [False, True])
async def test_o_gerente_nao_toma_o_nome_de_uma_pessoa(
    client, db, make_user, redis_falso, desabilitada
):
    cookies = await _admin(make_user)
    pessoa = await make_user(email="cairo@x.com")
    pessoa.name = "Cairo"
    pessoa.disabled_at = datetime.now(UTC) if desabilitada else None
    await db.commit()
    corpo = {"nome": " cairo ", "areas": ["vendas"], "digital": _digital(SENHA), "api_toda": True}
    r = await client.post("/api/gerentes-openbot", json=corpo, cookies=cookies)
    assert (r.status_code, r.json()["detail"]) == (409, {"code": "nome_de_usuario"})
    assert (await db.execute(select(GerenteAgente))).first() is None
    await db.refresh(pessoa)
    assert (pessoa.role, pessoa.disabled_at is not None) == (UserRole.USER, desabilitada)
    # O gerente que só lê não vira usuário: o nome dele não encosta no das pessoas.
    r = await client.post(
        "/api/gerentes-openbot", json={**corpo, "api_toda": False}, cookies=cookies
    )
    assert r.status_code == 201, r.text


async def test_sem_api_toda_nao_cria_usuario(client, db, make_user):
    cookies = await _admin(make_user)
    corpo = {"nome": "Pedidos", "areas": ["pedidos"], "digital": _digital("p" * 64)}
    r = await client.post("/api/gerentes-openbot", json=corpo, cookies=cookies)
    assert (r.status_code, r.json()["api_toda"]) == (201, False)
    assert (await db.execute(select(User).where(User.open_id.like("gerente:%")))).first() is None


async def test_o_gerente_le_as_regras(client, gerentao):
    m = (await client.get("/api/gerente-agente/regras", headers=_h())).json()
    assert m["gerais"] == list(gerente_regras.GERAIS)
    assert len(m["so_o_eduardo"]) == len(gerente_regras.BLOQUEADAS)
