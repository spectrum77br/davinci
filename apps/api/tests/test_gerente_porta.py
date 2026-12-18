"""A porta de leitura dos gerentes do OpenBot.

Eduardo, 14/12/2026: porta de leitura dos gerentes do OpenBot. Cada gerente lê, com senha própria,
só o que é das áreas dele, e nada do que ele chama muda o banco; o texto sai sem dado de pessoa e
com o número do pedido inteiro. A senha nasce no computador do agente: o administrador cadastra só a
digital dela, que não volta em resposta nenhuma."""

from __future__ import annotations

import hashlib
import importlib.util
import inspect
import re
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import event, func, select, text

import app.db as _db
from app.config import get_settings
from app.historico import nomes as nomes_do_historico
from app.models import (
    Alert,
    AlertaLeitura,
    AlertType,
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    Base,
    ChamadoCerebro,
    GerenteAgente,
    HistoricoEvento,
    OuvidoriaOcorrencia,
    OuvidoriaRobo,
    OuvidoriaRodada,
    PricingAccount,
    PricingPlatform,
    PricingTarefa,
    PricingTarefaResumo,
    Segment,
    UserRole,
)
from app.models.pricing_tarefa import AREAS
from app.routers import gerente_agente as rotas_do_agente
from app.security.jwt import issue_session_token
from app.services import (
    alertas_cerca,
    gerente_api,
    gerente_porta,
    ouvidoria,
    precos_tarefas_disparo,
    robo_juridico,
    sentry,
    sistema_mudancas,
    threema_envios,
    vigia_nota_cheia,
)
from app.services.alerts import emit_alert
from app.services.gerente_porta import OCULTO, mascarar

SENHA = "a" * 64
SENHA_TUDO = "b" * 64
BASE = "/api/gerente-agente"
ADMIN = "/api/gerentes-openbot"
ROTAS = tuple(
    f"/{r}" for r in "eu ocorrencias robos jobs-falhos alertas tarefas resumo regras".split()
)


def _digital(senha: str) -> str:
    return hashlib.sha256(senha.encode()).hexdigest()


def _h(senha: str = SENHA) -> dict[str, str]:
    return {"X-Gerente-Token": senha}


@pytest.fixture
async def limpo(db):
    """As tabelas da Ouvidoria não estão na limpeza do conftest."""

    async def _apagar():
        for tabela in ("ouvidoria_ocorrencias", "ouvidoria_rodadas", "ouvidoria_robos"):
            await db.execute(text(f"DELETE FROM {tabela}"))  # noqa: S608
        await db.commit()

    await _apagar()
    yield
    await db.rollback()
    await _apagar()


@pytest.fixture
async def agente(db, limpo):
    """Um gerente de Pedidos e Estoque, com o último uso recente (a rota não carimba de novo)."""
    g = GerenteAgente(
        nome="Gerente de Pedidos",
        areas=["pedidos", "estoque"],
        token_hash=_digital(SENHA),
        last_used_at=datetime.now(UTC),
    )
    db.add(g)
    await db.commit()
    return g


@pytest.fixture
async def agente_de_tudo(db, limpo):
    g = GerenteAgente(
        nome="Gerente geral",
        areas=list(gerente_porta.AREAS_DA_PORTA),
        token_hash=_digital(SENHA_TUDO),
        last_used_at=datetime.now(UTC),
    )
    db.add(g)
    await db.commit()
    return g


async def _get(client, rota: str, senha: str = SENHA, **params):
    r = await client.get(f"{BASE}{rota}", headers=_h(senha), params=params)
    assert r.status_code == 200, r.text
    return r.json()


# ================================================================ a senha


async def test_401_sem_senha_errada_revogada_e_com_senha_de_outro(client, db, agente, monkeypatch):
    monkeypatch.setattr(get_settings(), "nf_agent_token", "tok-nf-legado")
    cerebro = "senha-de-um-cerebro"
    revogada = "c" * 64
    db.add(ChamadoCerebro(nome="Cérebro", token_hash=_digital(cerebro)))
    db.add(
        GerenteAgente(
            nome="Cortado",
            areas=["pedidos"],
            token_hash=_digital(revogada),
            revoked_at=datetime.now(UTC),
        )
    )
    await db.commit()
    recusados = [
        {},
        {"X-Gerente-Token": ""},
        {"X-Gerente-Token": "   "},
        {"X-Gerente-Token": "errada"},
        {"X-Gerente-Token": revogada},
        {"X-Gerente-Token": _digital(SENHA)},  # a digital não é a senha
        {"X-Gerente-Token": cerebro},
        {"X-Gerente-Token": "tok-nf-legado"},
        {"X-Agent-Token": cerebro},
        {"X-Agent-Token": "tok-nf-legado"},
        {"X-Agent-Token": SENHA},
        {"Authorization": f"Bearer {SENHA}"},
    ]
    for cabecalho in recusados:
        for rota in (*ROTAS, "/robos/vigia_etiquetas"):
            r = await client.get(f"{BASE}{rota}", headers=cabecalho)
            assert r.status_code == 401, (cabecalho, rota)
            assert r.json()["detail"] == {"code": "gerente_agente_unauthorized"}
    assert (await client.get(f"{BASE}/eu", headers=_h())).status_code == 200


async def test_a_senha_do_gerente_nao_abre_outra_porta(client, agente):
    for rota in ("/api/ouvidoria/robos", "/api/alerts", ADMIN, "/api/chamados/agent/pendentes"):
        for cabecalho in (_h(), {"X-Agent-Token": SENHA}):
            r = await client.get(rota, headers=cabecalho)
            assert r.status_code in (401, 403, 404, 405), (rota, r.status_code)


async def test_carimba_o_ultimo_uso_no_maximo_uma_vez_por_minuto(client, db, agente):
    async def usar():
        await _get(client, "/eu")
        await db.refresh(agente)
        return agente.last_used_at

    for antes, muda in ((None, True), (timedelta(seconds=30), False), (timedelta(minutes=2), True)):
        agente.last_used_at = datetime.now(UTC) - antes if antes else None
        await db.commit()
        marcado = agente.last_used_at
        assert ((await usar()) != marcado) is muda, antes
    assert datetime.now(UTC) - agente.last_used_at < timedelta(seconds=30)


async def test_limite_de_chamadas_por_gerente(client, agente, agente_de_tudo, monkeypatch):
    contas: dict[str, int] = {}

    async def janela(*, key, limit, window_seconds):
        assert (limit, window_seconds) == (120, 60)
        contas[key] = contas.get(key, 0) + 1
        if contas[key] > 2:
            raise gerente_api.RateLimitError(retry_after=17)
        return 0

    monkeypatch.setattr(gerente_api, "sliding_window_check", janela)
    assert [(await client.get(f"{BASE}/eu", headers=_h())).status_code for _ in range(3)] == [
        200,
        200,
        429,
    ]
    r = await client.get(f"{BASE}/robos", headers=_h())
    assert r.status_code == 429 and r.json()["detail"] == {"code": "muitas_chamadas"}
    assert r.headers["Retry-After"] == "17"
    # a conta é de cada gerente: o outro segue, e a senha errada nem chega na conta
    assert (await client.get(f"{BASE}/eu", headers=_h(SENHA_TUDO))).status_code == 200
    await client.get(f"{BASE}/eu", headers=_h("errada"))
    assert set(contas) == {
        f"gerente-agente:rl:{agente.id}",
        f"gerente-agente:rl:{agente_de_tudo.id}",
    }


def test_a_senha_nao_fica_no_log_do_caddy():
    """O Caddy só esconde sozinho Cookie e Authorization: os três logs (o dos dois sites, que
    repassam /api/*, e o de erro, que sai pelo log geral) tiram a senha do gerente e a dos robôs."""
    caddy = (Path(__file__).resolve().parents[3] / "infra/caddy/Caddyfile").read_text()
    blocos = re.split(r"^\tlog \{$", caddy, flags=re.M)[1:]
    assert len(blocos) == 3
    for bloco in blocos:
        log = bloco.split("\n\t}\n", 1)[0]
        for cabecalho in ("X-Gerente-Token", "X-Agent-Token"):
            assert f"\t\t\t\trequest>headers>{cabecalho} delete\n" in log, (cabecalho, log)


def test_a_senha_nao_vai_para_o_sentry(monkeypatch):
    import sentry_sdk

    capturado: dict = {}
    monkeypatch.setattr(sentry, "_initialized", False)
    monkeypatch.setattr(get_settings(), "sentry_dsn", "https://chave@sentry.invalid/1")
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: capturado.update(kw))
    monkeypatch.setattr(sentry_sdk, "set_tag", lambda *a, **kw: None)
    assert sentry.init_sentry(component="teste") is True
    evento = {"request": {"headers": {"x-gerente-token": SENHA, "x-agent-token": "y", "host": "z"}}}
    capturado["event_scrubber"].scrub_event(evento)
    cabecalhos = {k: getattr(v, "value", v) for k, v in evento["request"]["headers"].items()}
    assert cabecalhos == {
        "x-gerente-token": "[Filtered]",
        "x-agent-token": "[Filtered]",
        "host": "z",
    }


# ================================================================ só leitura e só as áreas dele


def test_so_tem_get_e_todas_as_rotas_pedem_a_senha():
    rotas = rotas_do_agente.router.routes
    assert {r.path.removeprefix(BASE) for r in rotas} == {*ROTAS, "/robos/{chave}"}

    def dependencias(d):
        yield d.call
        for filha in d.dependencies:
            yield from dependencias(filha)

    for r in rotas:
        assert r.methods <= {"GET", "HEAD"}, r.path
        assert rotas_do_agente._agente in set(dependencias(r.dependant)), r.path


async def test_nenhuma_rota_do_agente_grava(client, db, agente, monkeypatch):
    async def nunca(*a, **kw):
        raise AssertionError("a porta não sincroniza o catálogo (isso grava)")

    monkeypatch.setattr(ouvidoria, "sincronizar_catalogo", nunca)
    comandos: list[str] = []

    def anotar(conn, cursor, comando, *resto):
        comandos.append(comando.lstrip().split(None, 1)[0].upper())

    motor = _db.engine.sync_engine
    event.listen(motor, "before_cursor_execute", anotar)
    try:
        for rota in (*ROTAS, "/robos/vigia_etiquetas"):
            await _get(client, rota)
    finally:
        event.remove(motor, "before_cursor_execute", anotar)
    assert "SELECT" in comandos
    assert not set(comandos) & {"INSERT", "UPDATE", "DELETE", "MERGE", "TRUNCATE"}
    # o catálogo aparece sem ter virado linha
    assert (await db.execute(select(func.count()).select_from(OuvidoriaRobo))).scalar_one() == 0


async def test_area_de_fora_e_403_e_valor_invalido_e_422(client, agente):
    for rota in (*ROTAS[1:-1], "/robos/vigia_etiquetas"):  # /regras vale para todos
        for area in ("juridico", "sistema", "nao_existe", ""):
            r = await client.get(f"{BASE}{rota}", headers=_h(), params={"area": area})
            assert r.status_code == 403, (rota, area, r.text)
            assert r.json()["detail"] == {"code": "area_nao_permitida"}
        r = await client.get(f"{BASE}{rota}", headers=_h(), params={"area": "pedidos"})
        assert r.status_code == 200, (rota, r.text)
    for rota, params in (
        ("/ocorrencias", {"status": "outra"}),
        ("/ocorrencias", {"dias": 61}),
        ("/ocorrencias", {"limit": 501}),
        ("/jobs-falhos", {"horas": 169}),
        ("/jobs-falhos", {"limit": 201}),
        ("/alertas", {"dias": 0}),
        ("/alertas", {"limit": 301}),
        ("/resumo", {"dias": 31}),
        ("/resumo", {"limit": 1001}),
    ):
        r = await client.get(f"{BASE}{rota}", headers=_h(), params=params)
        assert r.status_code == 422, (rota, params)


async def test_eu_diz_o_nome_as_areas_e_os_robos(client, db, agente):
    corpo = await _get(client, "/eu")
    assert corpo["nome"] == "Gerente de Pedidos"
    assert corpo["areas"] == [
        {"chave": "estoque", "rotulo": "Estoque"},
        {"chave": "pedidos", "rotulo": "Pedidos"},
    ]
    assert {r["chave"]: r["area"] for r in corpo["robos"]} == {
        c: a for c, a in gerente_porta.AREA_DO_ROBO.items() if a in ("pedidos", "estoque")
    }
    assert all(r["nome"] for r in corpo["robos"])
    assert datetime.fromisoformat(corpo["agora"]).utcoffset() is not None
    # a área que saiu do sistema não derruba a porta
    agente.areas = ["pedidos", "area_antiga"]
    await db.commit()
    assert [a["chave"] for a in (await _get(client, "/eu"))["areas"]] == ["pedidos"]


def test_todo_robo_tem_area_e_o_mapa_nao_tem_sobra():
    assert set(gerente_porta.AREA_DO_ROBO) == set(ouvidoria.ROBOS)
    assert set(gerente_porta.AREA_DO_ROBO.values()) <= set(gerente_porta.AREAS_DA_PORTA)
    assert gerente_porta.area_do_robo("vigia_etiquetas") == "pedidos"
    assert gerente_porta.area_do_robo("vigia_credenciais") == "sistema"
    assert gerente_porta.area_do_robo("robo_que_ainda_nao_existe") == "sistema"
    assert gerente_porta.AREAS_DA_PORTA == (*AREAS, "sistema")
    assert all(a["rotulo"] for a in gerente_porta.areas_out(gerente_porta.AREAS_DA_PORTA))


def test_mapa_dos_trabalhos():
    assert set(gerente_porta.AREA_DO_JOB) <= set(BackgroundJobType)
    esperado = {
        "ingest_bling_order": "pedidos",
        "export_notas_fiscais": "pedidos",
        "push_prices_batch": "vendas",
        "sync_bling_costs": "vendas",
        "conferir_precos": "vendas",
        "audit": "vendas",
        "import_listings": "vendas",
        "refresh_bling_stock": "estoque",
        "sync_product": "estoque",
        "sync_all": "estoque",
        "backfill_ml_stock": "estoque",
        "auto_link": "estoque",
        "auto_import_link": "estoque",
        "import_bling_products": "estoque",
    }
    for t in BackgroundJobType:
        # o tipo do banco e o texto dele (o `job_type` do alerta) dão a mesma área
        area = esperado.get(t.value, "sistema")
        assert gerente_porta.area_do_job(t) == gerente_porta.area_do_job(t.value) == area
    assert gerente_porta.area_do_job(None) == "sistema"


# ================================================================ a máscara


@pytest.mark.parametrize(
    "texto",
    [
        "Pedido 2000018123456789 sem etiqueta (pack 2000009876543210)",  # ML
        "Shopee 251214ABCD1234 parada e 2512345678 também",
        "TikTok 579712345678901234 sem NF",
        "Amazon 701-1234567-1234567 sem nota",
        "Bling 303842 (id 24123456789), NF 012345 e NF 25123456",
        "chave 35251212345678000195550010000123451123456789 autorizada",
        "ID 12345678 e 1234567890 no painel",
        "rastreio AD123456789BR e processo 0001234-56.2025.8.26.0100",
        "celular 2000018123456789 parado",  # o pedido de um celular, não um telefone
        "NCM do celular 8517.13.00 vazio e NCM do celular: 8517.13.00",
        "Celular 2026-12-14 08:15, whatsapp 14-12-2026 08:15",
        "anúncio do celular 12345678",
        "anúncio MLB1234567890 · sku a003.pi+a004.pi · R$ 1.234.567,89",
        "de 2025-2026, 14/12/2026 12:30, das 9:00-18:00",
        '{"pedido": 303842, "order_id": "2000018123456789", "nome_da_loja": "israel"}',
        "nome da loja: israel",
        "pedido do cliente: 2000018123456789, NF do comprador: 12345",
        "exception: x; autorização: y; receita: 12; description: z",
        "telefone: -, cpf: null, cliente: ",
        "https://app/pedidos-venda?numero=2000018123456789",
    ],
)
def test_mascara_deixa_os_numeros_da_operacao(texto):
    assert mascarar(texto) == texto


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("fale com ana.lima+x@exemplo.com.br.", "fale com [e-mail]."),
        ("CPF 529.982.247-25", "CPF [cpf]"),
        ("529982247-25 sem ponto", "[cpf] sem ponto"),
        ("comprou 52998224725 ontem", "comprou [cpf] ontem"),
        ("CNPJ 12.345.678/0001-95 e 12345678/0001-95", "CNPJ [cnpj] e [cnpj]"),
        ("(11) 98765-4321 ou +55 11 98765-4321", "[telefone] ou [telefone]"),
        ("11 98765-4321, 98765-4321 e (11) 3333-4444", "[telefone], [telefone] e [telefone]"),
        ("whats 11987654321 fone 1133334444", "whats [telefone] fone [telefone]"),
        ("celular 11987654321, celular: 98765-4321", "celular [telefone], celular: [telefone]"),
        ("celular 987654321 e celular (11) 98765 4321", "celular [telefone] e celular [telefone]"),
        ("entrega em 01310-100", "entrega em [cep]"),
        ("dados do cliente: Ana Lima", f"dados do cliente: {OCULTO}"),
        ("CPF do cliente: 52998224726", f"CPF do cliente: {OCULTO}"),
        ("cep: 01310100", f"cep: {OCULTO}"),
        ("cliente: Ana Lima · NF 123", f"cliente: {OCULTO} · NF 123"),
        ("Comprador: Ana Lima, pedido 303842", f"Comprador: {OCULTO}, pedido 303842"),
        ("Endereço: Rua A, 12, Centro; pedido 303842", f"Endereço: {OCULTO}; pedido 303842"),
        ("Destinatário = Ana\nNF 12", f"Destinatário = {OCULTO}\nNF 12"),
        (
            '{"buyer": {"name": "Ana", "x": [1]}, "pedido": 303842}',
            f'{{"buyer": {OCULTO}, "pedido": 303842}}',
        ),
        (
            '{"buyer_name": "Ana \\"A\\" Lima", "receiverAddress": "Rua A", "n": 1}',
            f'{{"buyer_name": "{OCULTO}", "receiverAddress": "{OCULTO}", "n": 1}}',
        ),
        (
            '{\\"telefone\\": \\"11987654321\\", \\"nf\\": 1}',
            f'{{\\"telefone\\": \\"{OCULTO}\\", \\"nf\\": 1}}',
        ),
        ("réu: Ana Lima | autor: Empresa", f"réu: {OCULTO} | autor: {OCULTO}"),
        (
            "IntegrityError: x [SQL: INSERT] [parameters: ('Ana', 'Rua A')]",
            "IntegrityError: x [SQL: INSERT] [parâmetros ocultos]",
        ),
        ("DETAIL: Failing row contains (1, Ana, Rua A).", f"DETAIL: Failing row contains {OCULTO}"),
        ("access_token=APP_USR-1234567890 venceu", f"access_token={OCULTO} venceu"),
    ],
)
def test_mascara_esconde_o_dado_de_pessoa(texto, esperado):
    assert mascarar(texto) == esperado


def test_mascara_nao_toca_no_pedido_da_linha_nem_com_cara_de_cpf():
    # o id do Bling tem 11 dígitos: um em cada cem bate com um CPF
    assert gerente_porta.cpf_valido("52998224725")
    assert not gerente_porta.cpf_valido("52998224726") and not gerente_porta.cpf_valido("1" * 11)
    assert mascarar("pedido 52998224725", manter=("52998224725",)) == "pedido 52998224725"
    assert mascarar("id 52998224725", manter=("bling:52998224725",)) == "id 52998224725"
    assert mascarar("id 52998224725", manter=("303842", None)) == "id [cpf]"


def test_corta_depois_de_mascarar():
    cortado = gerente_porta.texto_livre("x" * 10 + " 529.982.247-25 fim", 18)
    assert "529" not in cortado and len(cortado) <= 18 and cortado.endswith("…")
    assert gerente_porta.texto_livre(None, 10) is None


def test_dados_so_com_valor_simples_e_sem_gente():
    dados = {
        "bling_id": 52998224725,
        "pedido_marketplace": "52998224725",
        "valor": 10.5,
        "ok": True,
        "erro": "cliente: Ana, cpf 529.982.247-25",
        "nome": "Ana",
        "buyer_name": "Ana",
        "comprador": "Ana",
        "cliente": "Ana",
        "cpf": "1",
        "endereco_entrega": "Rua A",
        "telefone": "1",
        "email": "a@b.c",
        "reaberta_por": "Ana",
        "por_conta": {"israel": 2},
        "pedidos": ["1", "2"],
        "nada": None,
    }
    assert gerente_porta.dados_publicos(dados) == {
        "bling_id": 52998224725,
        "pedido_marketplace": "52998224725",
        "valor": 10.5,
        "ok": True,
        "erro": f"cliente: {OCULTO}, cpf [cpf]",
    }
    assert len(gerente_porta.dados_publicos({f"k{i}": i for i in range(50)})) == 20
    assert gerente_porta.dados_publicos([1]) == {} == gerente_porta.dados_publicos(None)


# ================================================================ ocorrências e robôs


@pytest.fixture
async def ouvidos(db, limpo):
    """Robôs de três áreas, com ocorrências abertas e fechadas e uma rodada."""
    agora = datetime.now(UTC)
    for chave in ("vigia_etiquetas", "vigia_flex", "robo_juridico", "denuncia_relatorio_threema"):
        d = ouvidoria.ROBOS[chave]
        db.add(
            OuvidoriaRobo(
                chave=chave,
                nome=d.nome,
                descricao=d.descricao,
                area=d.area,
                cadencia_texto=d.cadencia_texto,
                threema_recipients="ABCD1234",
            )
        )
    await db.flush()

    def oc(robo: str, chave: str, horas: float, *, pessoa=True, fechada_ha=None, **kw):
        o = OuvidoriaOcorrencia(
            robo_chave=robo,
            chave=chave,
            titulo=kw.pop("titulo", chave),
            precisa_pessoa=pessoa,
            aberta_em=agora - timedelta(hours=horas),
            ultima_vista_em=agora,
            fechada_em=agora - timedelta(days=fechada_ha) if fechada_ha is not None else None,
            fechamento="tratada" if fechada_ha is not None else None,
            fechada_por="Ana Lima" if fechada_ha is not None else None,
            **kw,
        )
        db.add(o)
        return o

    oc("vigia_etiquetas", "robo-sozinho", 1, pessoa=False)
    oc("vigia_etiquetas", "velha", 9)
    oc(
        "vigia_etiquetas",
        "bling:52998224725",
        2,
        titulo="Pedido 2000018123456789 sem etiqueta",
        detalhe="cliente: Ana Lima; CPF 529.982.247-25; id 52998224725, CEP 01310-100",
        acao="Responder para ana@exemplo.com",
        link="/pedidos-venda?numero=2000018123456789",
        plataforma="ml",
        conta="israel",
        pedido="2000018123456789",
        dados={"bling_id": 52998224725, "cliente": "Ana Lima", "por_conta": {"a": 1}},
    )
    oc("vigia_flex", "estoque-1", 3)
    oc("vigia_etiquetas", "fechada-ontem", 30, fechada_ha=1)
    oc("vigia_etiquetas", "fechada-velha", 900, fechada_ha=30)
    oc(
        "robo_juridico",
        "jusbrasil:1:20261214",
        1,
        titulo="Ana Lima: Jusbrasil falhou — tempo esgotado",
        detalhe=(
            "Processo 0001234-56.2025.8.26.0100 (Ana Lima). Tentativa 14/12 06:05: tempo esgotado."
        ),
        dados={"numero": "0001234-56.2025.8.26.0100", "processo_id": "x"},
    )
    oc("robo_juridico", "jusbrasil:2:20261214", 2, titulo="Caso 12: Jusbrasil falhou — x")
    for minutos, ok in ((5, True), (3000, False)):
        db.add(
            OuvidoriaRodada(
                robo_chave="vigia_etiquetas",
                iniciada_em=agora - timedelta(minutes=minutos),
                terminada_em=agora,
                ok=ok,
                resumo="3 conferidos",
                contadores={"conferidos": 3, "cliente": "Ana"},
                erro=None if ok else "email ana@exemplo.com",
            )
        )
    db.add(
        OuvidoriaRodada(
            robo_chave="denuncia_relatorio_threema",
            iniciada_em=agora,
            ok=False,
            erro="failed ['ABCD1234', '*XYZ1234']",
            contadores={},
        )
    )
    await db.commit()


async def test_ocorrencias_so_das_areas_na_ordem_da_tela(client, agente, agente_de_tudo, ouvidos):
    corpo = await _get(client, "/ocorrencias")
    assert [i["chave"] for i in corpo["itens"]] == [
        "bling:52998224725",
        "estoque-1",
        "velha",
        "robo-sozinho",
    ]
    contagem = {k: corpo[k] for k in ("total", "cortado", "abertas", "abertas_pessoa")}
    assert contagem == {"total": 4, "cortado": False, "abertas": 4, "abertas_pessoa": 3}
    # sem limite de área, as do jurídico entram na lista e na conta
    tudo = await _get(client, "/ocorrencias", SENHA_TUDO)
    assert (tudo["total"], tudo["abertas"], tudo["abertas_pessoa"]) == (6, 6, 5)

    so_estoque = await _get(client, "/ocorrencias", area="estoque")
    assert [i["area"] for i in so_estoque["itens"]] == ["estoque"]
    assert (so_estoque["abertas"], so_estoque["abertas_pessoa"]) == (1, 1)

    fechadas = await _get(client, "/ocorrencias", status="fechadas")
    assert [i["chave"] for i in fechadas["itens"]] == ["fechada-ontem"]
    assert fechadas["abertas"] == 4 and fechadas["itens"][0]["fechamento"] == "tratada"
    assert (await _get(client, "/ocorrencias", status="fechadas", dias=60))["total"] == 2
    todas = await _get(client, "/ocorrencias", status="todas")
    assert todas["total"] == 5 and todas["itens"][-1]["chave"] == "fechada-ontem"

    cortada = await _get(client, "/ocorrencias", limit=2)
    assert (cortada["total"], cortada["cortado"], len(cortada["itens"])) == (4, True, 2)
    assert (await _get(client, "/ocorrencias", precisa_pessoa="false"))["total"] == 1
    assert (await _get(client, "/ocorrencias", robo="vigia_flex"))["total"] == 1
    # o robô de outra área responde como o que não existe
    for robo in ("robo_juridico", "nao_existe"):
        r = await client.get(f"{BASE}/ocorrencias", headers=_h(), params={"robo": robo})
        assert r.status_code == 404 and r.json()["detail"] == {"code": "robo_nao_encontrado"}


async def test_ocorrencia_sem_dado_de_pessoa_e_com_o_pedido_inteiro(
    client, agente, agente_de_tudo, ouvidos
):
    r = await client.get(f"{BASE}/ocorrencias", headers=_h(SENHA_TUDO), params={"status": "todas"})
    for proibido in ("Ana Lima", "529.982.247-25", "01310-100", "exemplo.com", "fechada_por"):
        assert proibido not in r.text, proibido
    i = next(x for x in r.json()["itens"] if x["chave"] == "bling:52998224725")
    assert set(i) == {
        *("id", "robo", "robo_nome", "area", "chave", "plataforma", "conta", "pedido", "titulo"),
        *("detalhe", "acao", "link", "severidade", "precisa_pessoa", "aberta_em"),
        *("ultima_vista_em", "avisada_em", "fechada_em", "fechamento", "dados"),
    }
    assert i["titulo"] == "Pedido 2000018123456789 sem etiqueta"
    assert i["detalhe"] == f"cliente: {OCULTO}; CPF [cpf]; id 52998224725, CEP [cep]"
    assert i["dados"] == {"bling_id": 52998224725}
    assert i["link"] == "/pedidos-venda?numero=2000018123456789"
    assert (i["robo"], i["area"]) == ("vigia_etiquetas", "pedidos")
    assert i["robo_nome"] == ouvidoria.ROBOS["vigia_etiquetas"].nome
    assert datetime.fromisoformat(i["aberta_em"]).utcoffset() is not None
    # o Robô Jurídico chama o processo pelo nome do réu: sai o número, não o nome
    reu, caso = (
        next(x for x in r.json()["itens"] if x["chave"].startswith(f"jusbrasil:{n}:"))
        for n in (1, 2)
    )
    assert reu["titulo"] == f"{OCULTO}: Jusbrasil falhou — tempo esgotado"
    assert reu["detalhe"] == (
        f"Processo 0001234-56.2025.8.26.0100 ({OCULTO}). Tentativa 14/12 06:05: tempo esgotado."
    )
    assert reu["dados"]["numero"] == "0001234-56.2025.8.26.0100"
    assert caso["titulo"] == "Caso 12: Jusbrasil falhou — x"


def test_o_nome_do_reu_comprido_tambem_nao_sai():
    """O robô corta o título em 200 letras: com muitos réus, o ": Jusbrasil …" some dele."""
    reus = (
        "Loja Exemplo Comércio de Eletrônicos LTDA (ME), " * 4 + "Maria Souza, José Pereira Filho"
    )
    nome = robo_juridico._rotulo(SimpleNamespace(denuncia_caso_id=None, pedido=None, reu=reus), {})
    assert nome == reus and len(reus) > 200
    falhou = f"Processo 0001 ({nome}). Tentativa 14/12 06:05: tempo esgotado. Processo novo demora."
    de_fora = f"Processo 0001 ({nome}) ficou de fora da atualização de hoje (última tentativa: —)."
    for titulo, detalhe, esperado in (
        (f"{nome}: Jusbrasil falhou — x"[:200], falhou, falhou.replace(nome, OCULTO)),
        (
            f"{nome}: Jusbrasil não foi atualizado hoje"[:200],
            de_fora,
            de_fora.replace(nome, OCULTO),
        ),
        # nem se o robô mudar a frase do detalhe
        (f"{nome}: Jusbrasil falhou — x"[:200], f"O processo de {nome}", OCULTO),
        (f"{nome}: Jusbrasil falhou — x"[:200], None, None),
    ):
        assert gerente_porta._sem_reu(titulo, detalhe) == (OCULTO, esperado)
    for rotulo in ("Caso 12", "pedido 2000018123456789", "processo 7"):
        textos = (f"{rotulo}: Jusbrasil falhou — x", f"Processo 1 ({rotulo}). Tentativa 1: x")
        assert gerente_porta._sem_reu(*textos) == textos


async def test_a_nota_cheia_sai_com_todos_os_pedidos(client, db, agente, limpo):
    teto = vigia_nota_cheia._MAX_PEDIDOS_LISTADOS
    contas = {
        f"Shopee {c}": [str(300000 + c * 1000 + i) for i in range(teto // 5)] for c in range(5)
    }
    detalhe = vigia_nota_cheia._detalhe(contas)
    robo = ouvidoria.ROBOS["vigia_nota_cheia"]
    db.add(OuvidoriaRobo(chave=robo.chave, nome=robo.nome, area=robo.area))
    await db.flush()
    db.add(
        OuvidoriaOcorrencia(
            robo_chave=robo.chave,
            chave="sem_nota",
            titulo="400 sem nota",
            detalhe=detalhe,
            aberta_em=datetime.now(UTC),
            ultima_vista_em=datetime.now(UTC),
        )
    )
    await db.commit()
    (item,) = (await _get(client, "/ocorrencias"))["itens"]
    assert item["detalhe"] == detalhe and len(re.findall(r"\b30\d{4}\b", detalhe)) == teto


async def test_a_mascara_roda_fora_do_laco_de_eventos():
    (item,) = await gerente_porta._fora_do_laco(lambda x: {x: threading.get_ident()}, ["linha"])
    assert item["linha"] != threading.get_ident()


async def test_robos_e_o_detalhe_de_um(client, agente, agente_de_tudo, ouvidos):
    itens = {r["chave"]: r for r in (await _get(client, "/robos"))["itens"]}
    assert set(itens) == {
        c for c, a in gerente_porta.AREA_DO_ROBO.items() if a in ("pedidos", "estoque")
    }
    etiquetas = itens["vigia_etiquetas"]
    assert set(etiquetas) == {
        *("chave", "nome", "descricao", "area", "modo", "cadencia", "saude", "arquivado"),
        *("ultima_rodada_em", "ultima_rodada_ok", "ultima_rodada_resumo", "ultima_falha_em"),
        *("ultima_falha_erro", "abertas", "abertas_pessoa", "rodadas_hoje", "rodadas_hoje_ok"),
    }
    assert (etiquetas["abertas"], etiquetas["abertas_pessoa"]) == (3, 2)
    assert etiquetas["area"] == "pedidos" and etiquetas["arquivado"] is False
    # o robô sem linha no banco aparece como está no código, sem nunca ter rodado
    margem = itens["vigia_margem"]
    assert margem["modo"] == ouvidoria.ROBOS["vigia_margem"].modo_padrao
    assert margem["ultima_rodada_em"] is None and margem["abertas"] == 0

    r = await client.get(f"{BASE}/robos/vigia_etiquetas", headers=_h())
    assert r.status_code == 200 and "ana@exemplo.com" not in r.text
    corpo = r.json()
    assert corpo["robo"] == etiquetas
    assert [x["ok"] for x in corpo["rodadas"]] == [True, False]
    assert corpo["rodadas"][0]["contadores"] == {"conferidos": 3}
    for chave in ("robo_juridico", "vigia_credenciais", "nao_existe"):
        r = await client.get(f"{BASE}/robos/{chave}", headers=_h())
        assert r.status_code == 404 and r.json()["detail"] == {"code": "robo_nao_encontrado"}
    # nem os destinatários do Threema, nem o ID de quem não recebeu
    for rota in ("/robos", "/robos/denuncia_relatorio_threema"):
        r = await client.get(f"{BASE}{rota}", headers=_h(SENHA_TUDO))
        assert r.status_code == 200
        assert "ABCD1234" not in r.text and "XYZ1234" not in r.text


async def test_robo_excluido_do_codigo_nao_aparece_nem_as_ocorrencias_dele(
    client, db, agente, agente_de_tudo, ouvidos
):
    """M-1021 (17/12/2026): a linha do Vigia de Importação Pedidos Bling ficou no banco só pelo
    histórico da Ouvidoria. O Gerentão não vê o robô nem a ocorrência aberta dele (sem ele no mapa
    de áreas, cairia em `sistema` como se ainda rodasse)."""
    db.add(OuvidoriaRobo(chave="vigia_importacao", nome="Vigia de Importação Pedidos Bling"))
    await db.flush()
    db.add(
        OuvidoriaOcorrencia(
            robo_chave="vigia_importacao",
            chave="shopee:2612065DDMB1DH",
            titulo="Pago 05/12 13:10 e não caiu no Bling",
            precisa_pessoa=True,
            aberta_em=datetime.now(UTC),
            ultima_vista_em=datetime.now(UTC),
        )
    )
    await db.commit()
    for senha in (SENHA, SENHA_TUDO):
        robos = {r["chave"] for r in (await _get(client, "/robos", senha))["itens"]}
        assert "vigia_importacao" not in robos
        corpo = await _get(client, "/ocorrencias", senha, status="todas")
        assert "shopee:2612065DDMB1DH" not in {i["chave"] for i in corpo["itens"]}
        r = await client.get(f"{BASE}/robos/vigia_importacao", headers=_h(senha))
        assert r.status_code == 404
        r = await client.get(
            f"{BASE}/ocorrencias", headers=_h(senha), params={"robo": "vigia_importacao"}
        )
        assert r.status_code == 404


# ================================================================ os trabalhos que falharam


async def test_jobs_falhos(client, db, agente, agente_de_tudo, make_user):
    dono = await make_user()
    agora = datetime.now(UTC)

    def job(tipo: BackgroundJobType, horas: float, erro: str, status=None, **payload):
        db.add(
            BackgroundJob(
                type=tipo,
                status=status or BackgroundJobStatus.FAILED,
                created_by=dono.id,
                total=3,
                processed=1,
                payload=payload,
                result={"cliente": "Ana Lima"},
                error=erro,
                started_at=agora - timedelta(hours=horas, minutes=1),
                finished_at=agora - timedelta(hours=horas),
            )
        )

    t = BackgroundJobType
    job(
        t.INGEST_BLING_ORDER,
        1,
        "IntegrityError: pedido 52998224725 [parameters: ('Ana Lima',)]",
        event="order.created",
        sweep_attempts=2,
        bling_order_id=52998224725,
        segredo="Ana Lima",
    )
    job(t.AUTO_LINK, 2, "orphan_no_heartbeat")
    job(t.PUSH_PRICES_BATCH, 3, "platform_not_supported:temu", trigger="manual")
    job(t.SYNC_ALL, 30, "ReadTimeout")
    job(t.INGEST_BLING_ORDER, 1, "", status=BackgroundJobStatus.SUCCEEDED)
    await db.commit()

    r = await client.get(f"{BASE}/jobs-falhos", headers=_h())
    assert "Ana Lima" not in r.text
    corpo = r.json()
    assert corpo["cortado"] is False
    pedido, estoque = corpo["itens"]
    assert set(pedido) == {
        *("id", "type", "area", "trigger", "erro_tipo", "erro", "started_at", "finished_at"),
        *("total", "processed", "tentativas"),
    }
    assert (pedido["type"], pedido["area"]) == ("ingest_bling_order", "pedidos")
    assert (pedido["trigger"], pedido["tentativas"]) == ("order.created", 2)
    assert pedido["erro_tipo"] == "IntegrityError"
    assert pedido["erro"] == "IntegrityError: pedido 52998224725 [parâmetros ocultos]"
    assert (estoque["trigger"], estoque["erro_tipo"]) == (
        "auto_link",
        "orphan_no_heartbeat",
    )
    assert len((await _get(client, "/jobs-falhos", horas=48))["itens"]) == 3
    um = await _get(client, "/jobs-falhos", limit=1)
    assert um["cortado"] is True and len(um["itens"]) == 1
    tudo = await _get(client, "/jobs-falhos", SENHA_TUDO, area="vendas")
    assert [(i["trigger"], i["erro_tipo"]) for i in tudo["itens"]] == [
        ("manual", "platform_not_supported:temu")
    ]


def test_tipo_do_erro_nunca_leva_o_texto():
    for erro, esperado in (
        (None, None),
        ("  ", None),
        ("orphan_worker_restart", "orphan_worker_restart"),
        ("httpx.ReadTimeout: servidor de Ana", "ReadTimeout"),
        ("KeyError('ana')", "KeyError"),
        ("cliente Ana sem cadastro", "outro"),
        ("Token inválido da Ana", "outro"),
    ):
        assert gerente_porta.tipo_do_erro(erro) == esperado, erro


# ================================================================ os alertas


@pytest.fixture
def alerta(db):
    async def _emitir(title: str, dedupe_key: str | None = None, **kw) -> Alert:
        kw.setdefault("type", AlertType.GENERIC)
        kw.setdefault("escopo", "adm")
        a = await emit_alert(db, title=title, dedupe_key=dedupe_key, **kw)
        await db.commit()
        assert a is not None
        return a

    return _emitir


async def _alertas(client, senha: str = SENHA_TUDO, **params) -> dict[str, dict]:
    corpo = await _get(client, "/alertas", senha, **params)
    assert corpo["cortado"] is False
    titulos = [i["title"] for i in corpo["itens"]]
    assert len(titulos) == len(set(titulos))
    return {i["title"]: i for i in corpo["itens"]}


async def test_alertas_area_pela_chave(client, agente, agente_de_tudo, alerta):
    esperado = {}
    for prefixo, area in gerente_porta.AREA_DO_ALERTA:
        if prefixo in (alertas_cerca.PREFIXO_VENCIMENTO,):
            continue
        titulo = f"aviso {prefixo}"
        await alerta(titulo, f"{prefixo}1:2", message="texto", payload={"segredo": "Ana"})
        esperado[titulo] = area
    await alerta("trabalho", "sync_failure:job:1", payload={"job_type": "ingest_bling_order"})
    await alerta("dm", payload={"dm": {"platform": "ml"}})
    await alerta("prazo", payload={"atendimento_prazos": True})
    await alerta("Agente de atendimento: teto de custo do dia")
    await alerta("sem chave", type=AlertType.LOW_STOCK)
    await alerta("ninguém conhece", "chave_nova:1")
    esperado |= {
        "trabalho": "pedidos",
        "dm": "atendimento",
        "prazo": "atendimento",
        "Agente de atendimento: teto de custo do dia": "atendimento",
        "sem chave": "estoque",
        "ninguém conhece": "sistema",
    }
    achados = await _alertas(client, limit=300)
    assert {t: i["area"] for t, i in achados.items()} == esperado
    # o gerente de Pedidos e Estoque só recebe os dele, e a área escolhida restringe mais
    dele = await _alertas(client, SENHA)
    assert {t: i["area"] for t, i in dele.items()} == {
        t: a for t, a in esperado.items() if a in ("pedidos", "estoque")
    }
    so_um = await _alertas(client, SENHA, area="estoque")
    assert {i["area"] for i in so_um.values()} == {"estoque"}


async def test_alertas_sem_o_texto_do_cliente_nem_a_fatura(client, agente_de_tudo, alerta):
    segredo = "texto do cliente Ana Lima"
    await alerta("DM nova", message=segredo, payload={"dm": {"de": "Ana Lima"}})
    await alerta("DM calada", "dm_alerta_silencio:1", message=segredo)
    await alerta("NF segurada por CEP", "nf_cep_loja:303842", message=f"CEP 01310-100 {segredo}")
    await alerta(
        "Trabalho falhou",
        "sync_failure:job:9",
        message=segredo,
        payload={"job_type": "audit", "error": f"ValueError: {segredo}"},
    )
    await alerta(
        "Aluguel vence amanhã: R$ 5.000,00",
        "fatura_venc:1",
        message=segredo,
        payload={"link": "/faturas?id=1"},
    )
    await alerta(
        "Envio de preços",
        "preco_lote:1",
        message="Enviado por: Ana Lima <ana@exemplo.com>\n3 preços enviados",
    )
    await alerta(
        "Nota parada",
        "nf_parada:1",
        message="pedido 2000018123456789, fone (11) 98765-4321",
        payload={"link": "/pedidos-venda?numero=2000018123456789", "numeroloja": "x"},
        plataforma="ml",
        conta="israel",
    )
    r = await client.get(f"{BASE}/alertas", headers=_h(SENHA_TUDO))
    for proibido in ("Ana Lima", "5.000", "Aluguel", "01310-100", "/faturas", "payload", "exemplo"):
        assert proibido not in r.text, proibido
    itens = {i["title"]: i for i in r.json()["itens"]}
    assert itens["DM nova"]["message"] is None and itens["DM calada"]["message"] is None
    assert itens["NF segurada por CEP"]["message"] is None
    assert itens["Trabalho falhou"]["message"] == "ValueError"
    assert itens["Trabalho falhou"]["area"] == "vendas"
    fatura = itens[alertas_cerca.TITULO_VENCIMENTO]
    assert (fatura["message"], fatura["link"], fatura["area"]) == (
        alertas_cerca.MENSAGEM_VENCIMENTO,
        None,
        "contas",
    )
    assert itens["Envio de preços"]["message"] == "3 preços enviados"
    nota = itens["Nota parada"]
    assert set(nota) == {
        *("id", "created_at", "severity", "type", "tipo", "title", "message", "plataforma"),
        *("conta", "link", "area", "lido", "leituras"),
    }
    assert nota["message"] == "pedido 2000018123456789, fone [telefone]"
    assert nota["link"] == "/pedidos-venda?numero=2000018123456789"
    assert (nota["plataforma"], nota["conta"], nota["severity"]) == ("ml", "israel", "info")


async def test_alertas_pessoais_lidos_e_duplicados(client, db, agente_de_tudo, alerta, make_user):
    ana, bia = [await make_user(role=UserRole.ADMIN) for _ in range(2)]
    seg = Segment(name="Celular", slug="celular", sort_order=0)
    db.add(seg)
    await db.flush()
    tarefa = PricingTarefa(
        segment_id=seg.id, area="estoque", tarefa="1. conferir", cobranca_tipo="equipe"
    )
    linha = PricingTarefaResumo(
        lote_id="11111111-1111-1111-1111-111111111111",
        plataforma="mercadolivre",
        conta="israel",
        tarefa="x",
        modo="equipe",
        area="pedidos",
        erro=True,
    )
    db.add_all([tarefa, linha])
    await db.commit()
    # o "Escreva a melhoria" do Estoque e da Pedidos: uma cópia por administrador do ERP
    melhoria = {
        "type": AlertType.TABELA_PRECOS_MELHORIA,
        "escopo": "pessoal",
        "payload": {"resumo_id": str(linha.id), "tarefa_id": str(tarefa.id)},
    }
    chave = f"precos_resumo:{linha.id}"
    copias = [await alerta("Melhoria", chave, user_id=u.id, **melhoria) for u in (ana, bia)]
    # a linha do Resumo já apagada: vale a tarefa, e sem ela o link
    sumida = "22222222-2222-2222-2222-222222222222"
    for titulo, payload, dedupe in (
        ("Pela tarefa", {"resumo_id": sumida, "tarefa_id": str(tarefa.id)}, "precos_resumo:2"),
        ("Pelo link", {"link": "/pricing/resumo?dept=celular"}, "precos_resumo:3"),
        ("Perdido", {"resumo_id": sumida}, "precos_resumo:4"),
    ):
        await alerta(titulo, dedupe, type=AlertType.TABELA_PRECOS_MELHORIA, payload=payload)
    # o pessoal de outro tipo não sai; o dirigido a dois administradores sai uma vez
    await alerta("Nova tarefa para Ana", user_id=ana.id, escopo="pessoal")
    for u in (ana, bia):
        await alerta("M-19 pronta", "mudanca:1:pronta", user_id=u.id, dirigido=True)
    repetido = await alerta("Repetido", "chave:1")
    repetido.duplicado_de = copias[0].id
    velho = await alerta("Velho", "chave:2")
    velho.created_at = datetime.now(UTC) - timedelta(days=9)
    await db.commit()

    achados = await _alertas(client)
    assert {t: i["area"] for t, i in achados.items()} == {
        "Melhoria": "pedidos",
        "Pela tarefa": "estoque",
        "Pelo link": "vendas",
        "Perdido": "sistema",
        "M-19 pronta": "sistema",
    }
    assert all(i["lido"] is False and i["leituras"] == 0 for i in achados.values())
    assert "Velho" in await _alertas(client, dias=10)

    # lida por alguém (qualquer cópia) = lida; some da lista padrão e volta com so_nao_lidos=false
    db.add(AlertaLeitura(alert_id=copias[0].id, user_id=ana.id))
    await db.commit()
    assert "Melhoria" not in await _alertas(client)
    todos = await _alertas(client, so_nao_lidos="false")
    assert (todos["Melhoria"]["lido"], todos["Melhoria"]["leituras"]) == (True, 1)
    assert todos["Pela tarefa"]["lido"] is False
    # ler não é marcar como lido
    n = (await db.execute(select(func.count()).select_from(AlertaLeitura))).scalar_one()
    assert n == 1

    assert (await _get(client, "/alertas", SENHA_TUDO, limit=2))["cortado"] is True


async def test_a_enxurrada_de_uma_area_nao_esconde_o_alerta_de_outra(
    client, db, agente_de_tudo, alerta, monkeypatch
):
    monkeypatch.setattr(gerente_porta, "PAGINA_ALERTAS", 3)
    agora = datetime.now(UTC)
    for n in range(2):
        a = await alerta(f"Crédito baixo {n}", f"mkt_credito_baixo:{n}")
        a.created_at = agora - timedelta(hours=5 + n)
    for n in range(7):  # mais novos, e todos da mesma hora: a página nova não repete nem pula
        a = await alerta(f"Falha {n}", f"sync_failure:{n}")
        a.created_at = agora - timedelta(hours=1)
    await db.commit()

    async def titulos(**params):
        corpo = await _get(client, "/alertas", SENHA_TUDO, **params)
        return corpo["cortado"], [i["title"] for i in corpo["itens"]]

    assert await titulos(area="marketing") == (False, ["Crédito baixo 0", "Crédito baixo 1"])
    assert await titulos(area="marketing", limit=1) == (True, ["Crédito baixo 0"])
    # a área sem nada não diz que foi cortada
    assert await titulos(area="juridico") == (False, [])
    cortou, vendas = await titulos(area="vendas")
    assert not cortou and sorted(vendas) == [f"Falha {n}" for n in range(7)]
    assert await titulos(area="vendas", limit=6) == (True, vendas[:6])
    cortou, tudo = await titulos()
    assert not cortou and tudo == [*vendas, "Crédito baixo 0", "Crédito baixo 1"]


async def test_alertas_sem_nome_de_gente_nos_avisos_do_sistema(client, agente_de_tudo, alerta):
    """Os textos são os que o próprio DaVinci monta: se ele mudar a frase, isto acusa."""
    d = SimpleNamespace(chave="denuncia_relatorio", nome="Relatório da Denúncia")
    maria = SimpleNamespace(
        name="Maria Souza (SP)", email="", open_id="x", disabled_at=1, status="", threema=""
    )
    avisos = (threema_envios._motivo_usuario(maria), "contato Carlos Pereira inativo")
    await threema_envios._sino_ninguem(d, SimpleNamespace(avisos=avisos, escopo=None))
    # a cobrança da Contas que não chegou: o usuário e o Agente (fornecedor ou cliente)
    partes = [
        precos_tarefas_disparo._Parte(
            "usuario",
            [],
            precos_tarefas_disparo.texto_sem_centro(
                "Pagar o aluguel do galpão",
                ["Centro de custo: CD", "Agente: José Carlos Pereira, Beto Reis"],
                informativo=False,
            ),
            [],
            motivo=precos_tarefas_disparo._motivo_do_usuario(maria),
        )
    ]
    tarefa = SimpleNamespace(id="t", segment_id=None, area="contas")
    await precos_tarefas_disparo._avisar_falha_do_informativo(
        tarefa, partes, datetime.now(UTC), {}, cobranca=True
    )
    frase = "espera o clique do Eduardo ou do Thorfinn"
    assert frase in inspect.getsource(sistema_mudancas)
    await alerta(f"✋ M-12 {frase}", "mudanca:1:segurada")

    r = await client.get(f"{BASE}/alertas", headers=_h(SENHA_TUDO))
    for nome in ("Maria", "Souza", "Carlos", "Pereira", "Beto", "Eduardo", "Thorfinn"):
        assert nome not in r.text, nome
    itens = {i["title"]: i for i in r.json()["itens"]}
    assert itens["Threema: ninguém recebe 'Relatório da Denúncia'"]["message"] == (
        "Este aviso não está saindo: ninguém da lista em Cadastros › Threema tem Threema válido"
        " e ativo."
    )
    assert "✋ M-12 espera o clique de quem aprova" in itens
    (cobranca,) = (i for t, i in itens.items() if "cobrança" in t)
    assert cobranca["message"] == (
        "Cobrança não enviada: o usuário da tarefa está desativado\n"
        "Tarefa: Pagar o aluguel do galpão\n\n"
        f"Centro de custo: CD\nAgente: {OCULTO}"
    )


# ================================================================ o Gerente


@pytest.fixture
async def gerente(db, make_user):
    ana = await make_user(email="ana.lima@empresa.com")
    ana.name = "Ana Lima"
    seg = Segment(name="Celular", slug="celular", sort_order=0)
    db.add(seg)
    await db.flush()
    conta = PricingAccount(
        user_id=ana.id,
        name="israel",
        platform=PricingPlatform.ML,
        segment_id=seg.id,
        commission=Decimal("0.14"),
    )
    db.add(conta)
    await db.flush()

    def tarefa(area: str, texto: str, **kw) -> PricingTarefa:
        t = PricingTarefa(
            segment_id=seg.id,
            area=area,
            plataformas=["mercadolivre"],
            conta_ids=[conta.id],
            tarefa=texto,
            cobranca_tipo="usuario",
            cobranca_usuario_id=ana.id,
            criado_por=ana.id,
            **kw,
        )
        db.add(t)
        return t

    estoque = tarefa("estoque", "ads 1. conferir o saldo, 2. endereço: ver o CEP")
    tarefa("estoque", "antiga", ativo=False)
    tarefa("vendas", "preço do dia")
    agora = datetime.now(UTC)

    def linha(area: str, dias: float, modo: str, resumo: str, detalhe: str | None = None, **kw):
        db.add(
            PricingTarefaResumo(
                lote_id="11111111-1111-1111-1111-111111111111",
                tarefa_id=estoque.id if area == "estoque" else None,
                plataforma="mercadolivre",
                conta="israel",
                tarefa="conferir",
                executada_em=agora - timedelta(days=dias),
                modo=modo,
                area=area,
                resumo=resumo,
                erro=detalhe is not None,
                erro_detalhe=detalhe,
                **kw,
            )
        )

    await db.flush()
    linha("estoque", 0.1, "equipe", "Cobrança enviada à equipe 1 (Ana Lima, Bia)")
    linha(
        "estoque",
        0.2,
        "usuario",
        "Não cobrada: Ana Lima sem Threema",
        "não recebeu: Ana Lima",
        melhoria="nota",
        melhoria_por=ana.id,
        melhoria_equipe="Endereço: conferir o CEP antes das 10h, CPF 529.982.247-25",
        melhoria_equipe_por=ana.id,
        melhoria_equipe_em=agora,
    )
    linha("pedidos", 0.3, "plataforma", "Conta israel: anúncio está desativado")
    linha("vendas", 0.1, "equipe", "de outra área")
    linha("estoque", 5, "equipe", "velha")
    await db.commit()
    return SimpleNamespace(ana=ana, estoque=estoque)


async def test_tarefas_do_gerente(client, agente, agente_de_tudo, gerente):
    r = await client.get(f"{BASE}/tarefas", headers=_h())
    assert str(gerente.ana.id) not in r.text and "Ana Lima" not in r.text
    (t,) = r.json()["itens"]
    assert t == {
        "id": str(gerente.estoque.id),
        "area": "estoque",
        "tarefa": "ads 1. conferir o saldo, 2. endereço: ver o CEP",
        "titulo": "ads",
        # a tarefa é instrução: "endereço: …" aqui não é dado de ninguém
        "itens": [{"n": 1, "texto": "conferir o saldo"}, {"n": 2, "texto": "endereço: ver o CEP"}],
        "tipo": "ads",
        "plataformas": ["mercadolivre"],
        "contas": [{"nome": "israel", "plataforma": "mercadolivre"}],
        "vezes_por_dia": 1,
        "dia_da_semana": None,
        "fim_de_semana": False,
        "cobranca_tipo": "usuario",
        "ativo": True,
        "ultimo_disparo_em": None,
    }
    com_as_desligadas = (await _get(client, "/tarefas", inativas="true"))["itens"]
    assert [i["ativo"] for i in com_as_desligadas] == [True, False]
    tudo = (await _get(client, "/tarefas", SENHA_TUDO))["itens"]
    assert [i["area"] for i in tudo] == ["vendas", "estoque"]
    # a área "sistema" não tem aba no Gerente
    for rota in ("/tarefas", "/resumo"):
        assert (await _get(client, rota, SENHA_TUDO, area="sistema"))["itens"] == []


async def test_resumo_do_gerente_sem_nome_de_funcionario(client, agente, gerente):
    r = await client.get(f"{BASE}/resumo", headers=_h())
    for proibido in ("Ana Lima", "Bia", str(gerente.ana.id), "de outra área"):
        assert proibido not in r.text, proibido
    corpo = r.json()
    assert corpo["cortado"] is False
    por_modo = {i["modo"]: i for i in corpo["itens"]}
    assert len(corpo["itens"]) == 3
    assert set(por_modo["equipe"]) == {
        *("id", "area", "executada_em", "plataforma", "conta", "tarefa_id", "tarefa", "modo"),
        *("resumo", "erro", "erro_detalhe", "melhoria_equipe", "melhoria_equipe_em"),
    }
    assert por_modo["equipe"]["resumo"] == "Cobrança enviada à equipe 1"
    assert por_modo["equipe"]["tarefa_id"] == str(gerente.estoque.id)
    usuario = por_modo["usuario"]
    assert usuario["resumo"] == "Não cobrada: o usuário da tarefa sem Threema"
    assert usuario["erro_detalhe"] == "não recebeu: parte de quem recebe"
    # a orientação é instrução, como a tarefa: só o documento some
    assert usuario["melhoria_equipe"] == "Endereço: conferir o CEP antes das 10h, CPF [cpf]"
    assert usuario["melhoria_equipe_em"]
    # o texto do robô fala da conta, não de gente: sai como está
    assert por_modo["plataforma"]["resumo"] == "Conta israel: anúncio está desativado"

    assert len((await _get(client, "/resumo", dias=10))["itens"]) == 4
    assert [i["modo"] for i in (await _get(client, "/resumo", so_erro="true"))["itens"]] == [
        "usuario"
    ]
    um = await _get(client, "/resumo", limit=1)
    assert um["cortado"] is True and len(um["itens"]) == 1


def test_os_textos_da_cobranca_de_verdade_saem_sem_o_nome():
    """As frases são montadas pelo próprio disparo: se ele mudar o texto, isto acusa."""
    parte = precos_tarefas_disparo._Parte
    ana = SimpleNamespace(
        name="Ana Lima", email="a@b.c", open_id="x", disabled_at=None, status="active", threema=""
    )
    conta = SimpleNamespace(id=1)
    enviada = parte("1", [conta], "t", [ana], equipe=1)
    enviada.recebeu, enviada.falhou = ["Ana Lima", "Bia (SP)"], ["Caio Reis"]
    do_usuario = parte("usuario", [conta], "t", [ana])
    do_usuario.recebeu = ["Ana Lima"]
    sem = parte("usuario", [conta], "t", [], motivo=precos_tarefas_disparo._motivo_do_usuario(ana))
    # nome com parêntese, no meio da lista e em duas equipes
    outra = parte("2", [conta], "t", [ana], equipe=2)
    enviada.recebeu.append("Caio Reis")
    outra.recebeu = ["Caio (RJ)", "Ana Lima"]
    ana_sp = SimpleNamespace(**{**vars(ana), "name": "Ana Lima (SP)"})
    sem_sp = parte(
        "usuario", [conta], "t", [], motivo=precos_tarefas_disparo._motivo_do_usuario(ana_sp)
    )
    for partes in ([enviada], [do_usuario], [sem], [enviada, sem], [enviada, outra], [sem_sp]):
        r = precos_tarefas_disparo._resultado_da_conta(conta, partes)
        assert any(n in f"{r.resumo} {r.detalhe}" for n in ("Ana", "Bia", "Caio"))
        for texto_ in (r.resumo, r.detalhe):
            limpo = gerente_porta.sem_funcionario(texto_) or ""
            assert not re.search(r"Ana|Lima|Bia|Caio|Reis", limpo), limpo
    resumo = precos_tarefas_disparo._resultado_da_conta(conta, [enviada, outra]).resumo
    assert gerente_porta.sem_funcionario(resumo) == "Cobrança enviada à equipe 1 e à equipe 2"
    # o envio que falhou para alguns: fica o erro
    enviada.detalhe = "ReadTimeout: demorou"
    for falhou in (["Caio Reis"], ["Ana (SP)", "Bia (RJ)"]):
        enviada.falhou = falhou
        assert gerente_porta.sem_funcionario(
            precos_tarefas_disparo._falha_do_informativo(enviada)
        ) == (f"{precos_tarefas_disparo.MOTIVO_FALHOU} (ReadTimeout: demorou)")


# ================================================================ o administrador


def _novo(**kw) -> dict:
    return {"nome": "Gerente de Vendas", "areas": ["vendas"], "digital": _digital("v"), **kw}


@pytest.fixture
async def admin(make_user, auth_as, db):
    u = await make_user(role=UserRole.ADMIN)
    u.name = "Eduardo"
    await db.commit()
    auth_as(u)
    return u


async def test_cadastro_so_para_administrador(client, db, make_user, auth_as, agente):
    auth_as(await make_user(role=UserRole.USER))
    for metodo, rota, corpo in (
        ("GET", ADMIN, None),
        ("POST", ADMIN, _novo()),
        ("PATCH", f"{ADMIN}/{agente.id}", {"areas": ["vendas"]}),
        ("DELETE", f"{ADMIN}/{agente.id}", None),
    ):
        r = await client.request(metodo, rota, json=corpo)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "admin_only", metodo
    auth_as(None)
    assert (await client.get(ADMIN)).status_code == 401
    await db.refresh(agente)
    assert agente.revoked_at is None and agente.areas == ["pedidos", "estoque"]


async def test_cadastrar_listar_trocar_e_revogar(client, db, admin, limpo):
    senha = "d" * 64
    digital = _digital(senha)
    r = await client.post(
        ADMIN,
        json={
            "nome": "  Gerente de Vendas ",
            "areas": ["sistema", "vendas", "vendas"],
            "digital": f" {digital.upper()} ",
        },
    )
    assert r.status_code == 201, r.text
    item = r.json()
    assert digital not in r.text.lower() and "digital" not in item and "token_hash" not in item
    assert set(item) == {*("id", "nome", "areas", "api_toda", "criado_por", "created_at")} | {
        "last_used_at",
        "revoked_at",
    }
    assert (item["nome"], item["areas"], item["criado_por"]) == (
        "Gerente de Vendas",
        ["vendas", "sistema"],
        "Eduardo",
    )
    # a senha já abre a porta, com as áreas dela
    eu = await _get(client, "/eu", senha)
    assert [a["chave"] for a in eu["areas"]] == ["vendas", "sistema"]

    velho = GerenteAgente(
        nome="Cortado", areas=["vendas"], token_hash=_digital("x"), revoked_at=datetime.now(UTC)
    )
    db.add(velho)
    await db.commit()
    assert (await client.post(ADMIN, json=_novo(nome="Mais novo"))).status_code == 201
    r = await client.get(ADMIN)
    assert digital not in r.text and "token_hash" not in r.text
    corpo = r.json()
    assert corpo["areas"] == gerente_porta.areas_out(gerente_porta.AREAS_DA_PORTA)
    assert corpo["areas"][-1] == {"chave": "sistema", "rotulo": "Sistema"}
    assert [i["nome"] for i in corpo["itens"]] == ["Mais novo", "Gerente de Vendas", "Cortado"]
    assert corpo["itens"][1]["last_used_at"] is not None
    assert corpo["itens"][2]["criado_por"] is None

    url = f"{ADMIN}/{item['id']}"
    r = await client.patch(url, json={"areas": ["pedidos"]})
    assert r.status_code == 200 and r.json()["areas"] == ["pedidos"]
    assert r.json()["criado_por"] == "Eduardo"
    assert [a["chave"] for a in (await _get(client, "/eu", senha))["areas"]] == ["pedidos"]
    for areas in ([], ["nao_existe"]):
        assert (await client.patch(url, json={"areas": areas})).status_code == 422

    r = await client.delete(url)
    assert r.status_code == 204 and r.content == b""
    g = (await db.execute(select(GerenteAgente).where(GerenteAgente.nome == item["nome"]))).scalar()
    await db.refresh(g)
    revogada_em = g.revoked_at
    assert revogada_em is not None
    assert (await client.delete(url)).status_code == 204
    await db.refresh(g)
    assert g.revoked_at == revogada_em  # repetir não muda a data
    assert (await client.get(f"{BASE}/eu", headers=_h(senha))).status_code == 401
    r = await client.patch(url, json={"areas": ["vendas"]})
    assert r.status_code == 409 and r.json()["detail"] == {"code": "revogada"}
    fora = f"{ADMIN}/11111111-1111-1111-1111-111111111111"
    for r in (await client.patch(fora, json={"areas": ["vendas"]}), await client.delete(fora)):
        assert r.status_code == 404 and r.json()["detail"] == {"code": "not_found"}


async def test_cadastro_recusa_o_invalido_e_o_repetido(client, db, admin, limpo):
    for errado in (
        {"nome": "   "},
        {"nome": "x" * 81},
        {"areas": []},
        {"areas": ["vendas", "nao_existe"]},
        {"digital": "z" * 64},
        {"digital": "a" * 63},
        {"digital": ""},
    ):
        r = await client.post(ADMIN, json=_novo(**errado))
        assert r.status_code == 422, errado
        # o erro diz o campo em `loc`, que é como a tela escolhe a frase
        assert next(iter(errado)) in r.json()["detail"][0]["loc"]
    assert (await client.post(ADMIN, json=_novo(nome="x" * 80))).status_code == 201
    r = await client.post(ADMIN, json=_novo(nome="X" * 80, digital=_digital("outra")))
    assert r.status_code == 409 and r.json()["detail"] == {"code": "nome_repetido"}
    r = await client.post(ADMIN, json=_novo(nome="Outro"))
    assert r.status_code == 409 and r.json()["detail"] == {"code": "digital_repetida"}
    # o revogado também conta: a senha cortada não volta, nem com outro nome
    (g,) = (await db.execute(select(GerenteAgente))).scalars().all()
    assert (await client.delete(f"{ADMIN}/{g.id}")).status_code == 204
    for nome in ("Outro", "x" * 80):
        r = await client.post(ADMIN, json=_novo(nome=nome))
        assert r.status_code == 409 and r.json()["detail"] == {"code": "digital_repetida"}
    # mas o nome fica livre: trocar a senha (revogar e cadastrar a nova) não muda o nome do gerente
    for digital in ("nova", "mais nova"):
        r = await client.post(ADMIN, json=_novo(nome="X" * 80, digital=_digital(digital)))
        assert r.status_code == 201, r.text
        repetido = await client.post(ADMIN, json=_novo(nome="x" * 80, digital=_digital("outra")))
        assert repetido.json()["detail"] == {"code": "nome_repetido"}
        assert (await client.delete(f"{ADMIN}/{r.json()['id']}")).status_code == 204


async def test_dois_cadastros_ao_mesmo_tempo_dao_409(client, admin, limpo, monkeypatch):
    """Quem passou pela conferência antes de o outro gravar cai na regra do banco: 409, não 500."""
    from app.routers import gerentes_openbot

    assert (await client.post(ADMIN, json=_novo())).status_code == 201
    de_verdade = gerentes_openbot._repetido
    vezes = []

    async def cega_na_primeira(*a):
        vezes.append(1)
        return None if len(vezes) % 2 else await de_verdade(*a)

    monkeypatch.setattr(gerentes_openbot, "_repetido", cega_na_primeira)
    r = await client.post(ADMIN, json=_novo(nome="GERENTE DE VENDAS", digital=_digital("w")))
    assert r.status_code == 409 and r.json()["detail"] == {"code": "nome_repetido"}
    r = await client.post(ADMIN, json=_novo(nome="Outro"))
    assert r.status_code == 409 and r.json()["detail"] == {"code": "digital_repetida"}


async def test_historico_diz_quem_cadastrou_sem_guardar_a_digital(client, db, make_user, limpo):
    u = await make_user(role=UserRole.ADMIN)
    token, _, _ = issue_session_token(sub=u.open_id, role=u.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    digital = _digital("h")
    r = await client.post(ADMIN, json=_novo(digital=digital))
    assert r.status_code == 201, r.text
    ev = (
        await db.execute(select(HistoricoEvento).where(HistoricoEvento.ator_id == u.id))
    ).scalar_one()
    assert (ev.corpo, ev.tela, ev.acao) == (
        None,
        "Cadastros › Usuários › Tarefas › Gerentes do OpenBot",
        "cadastrou um gerente do OpenBot",
    )
    sobra = await db.execute(
        text("SELECT count(*) FROM historico_alteracao h WHERE h::text LIKE :d"),
        {"d": f"%{digital}%"},
    )
    assert sobra.scalar_one() == 0
    # e o detalhe sai em português
    campos = ("nome", "areas", "token_hash", "created_by", "revoked_at")
    assert [nomes_do_historico.nome_campo(c, "gerente_agentes") for c in campos] == [
        "Nome",
        "Áreas",
        "Digital da senha",
        "Cadastrado por",
        "Revogado em",
    ]


# ================================================================ a migration 0666


async def _desenho(db, schema: str) -> tuple[list[tuple], ...]:
    """Colunas, chaves e índices da `gerente_agentes` num schema (sem o nome do schema)."""
    colunas = await db.execute(
        text(
            "SELECT column_name, data_type, udt_name, is_nullable, column_default"
            " FROM information_schema.columns WHERE table_schema = :s"
            " AND table_name = 'gerente_agentes' ORDER BY column_name"
        ),
        {"s": schema},
    )
    chaves = await db.execute(
        text(
            "SELECT c.conname, c.contype::text, c.confdeltype::text,"
            " replace(pg_get_constraintdef(c.oid), :q, '')"
            " FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid"
            " JOIN pg_namespace n ON n.oid = t.relnamespace"
            " WHERE n.nspname = :s AND t.relname = 'gerente_agentes'"
            # o PG 18 lista também os NOT NULL como restrição
            " AND c.contype IN ('p', 'u', 'f') ORDER BY c.conname"
        ),
        {"s": schema, "q": f"{schema}."},
    )
    indices = await db.execute(
        text(
            "SELECT indexname, replace(indexdef, :q, '') FROM pg_indexes"
            " WHERE schemaname = :s AND tablename = 'gerente_agentes' ORDER BY indexname"
        ),
        {"s": schema, "q": f"{schema}."},
    )
    return tuple([tuple(x) for x in achado.all()] for achado in (colunas, chaves, indices))


async def test_migration_0666_igual_ao_modelo_e_desce(db):
    spec = importlib.util.spec_from_file_location(
        "migration_0666",
        Path(__file__).resolve().parents[1] / "alembic/versions/0666_gerente_agentes.py",
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0666_gerente_agentes"
    assert mod.down_revision == "0665_quem_fez_com_nome"
    modelo = Base.metadata.schema
    r = f"{modelo}_m0666"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(text(f'CREATE TABLE "{r}".users (id uuid PRIMARY KEY)'))
    await db.commit()
    mod.SCHEMA = r

    async def _rodar(funcao):
        conn = await db.connection()

        def _na_conexao(c):
            with Operations.context(MigrationContext.configure(c)):
                funcao()

        await conn.run_sync(_na_conexao)
        await db.commit()

    try:
        await _rodar(mod.upgrade)
        desenho = await _desenho(db, r)
        assert [len(x) for x in desenho] == [11, 4, 3]
        assert desenho == await _desenho(db, modelo)
        # o administrador (ou o usuário dele) apagado só solta o gerente
        u = "11111111-1111-1111-1111-111111111111"
        # `r` é o schema de rascunho deste teste (nome fixo): nada de fora entra no SQL.
        for sql in (
            f"INSERT INTO \"{r}\".users VALUES ('{u}')",  # noqa: S608
            f'INSERT INTO "{r}".gerente_agentes (id, nome, areas, token_hash, created_by, user_id)'  # noqa: S608
            f" VALUES ('{u}', 'a', '{{vendas}}', 'x', '{u}', '{u}')",
            f'DELETE FROM "{r}".users',  # noqa: S608
        ):
            await db.execute(text(sql))
        solto = await db.execute(text(f'SELECT created_by, user_id FROM "{r}".gerente_agentes'))  # noqa: S608
        assert tuple(solto.one()) == (None, None)
        await db.commit()
        await _rodar(mod.downgrade)
        assert await _desenho(db, r) == ([], [], [])
    finally:
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
