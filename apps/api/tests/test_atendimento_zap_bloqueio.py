# ruff: noqa: S105, S106, F811  (segredos de teste; fixtures importadas do apoio)
"""Zap — o bloqueio da CONTA pela Meta (08/12/2026).

O que o dono viu na tela "Números do WhatsApp" em 08/12/2026 e o que muda:

1. Dream 2 e Locafacil com o "Último erro" vermelho ("A Meta restringiu a conta do
   WhatsApp") 13 dias depois de a Meta devolver a conta: a devolução (REINSTATE) agora
   limpa a frase do bloqueio — e só ela (erro de outra coisa fica).
2. Salloja e site uranyx com o envio "ligado" numa conta bloqueada: o aviso de bloqueio
   (`account_update`) agora PAUSA o número que estava mandando, e a devolução NÃO religa
   sozinha — o número fica esperando o administrador (nos 3 bloqueios de 11 e 12/2026 a
   conta caiu de novo de 1 a 2 min depois da primeira resposta mandada por ela).
3. Vita ("Preparando", no celular de alguém) dizendo "use Registrar, com o PIN de 6
   dígitos": fora da API numa etapa em que isso é o esperado, o texto e a pill mudam.

E a migration 0591, que acerta as linhas que já estavam assim.
"""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import update

from app.models import (
    AtendimentoCanal,
    AtendimentoZapConta,
    AtendimentoZapNumero,
    Base,
    User,
    UserRole,
)
from app.services.atendimento import enviar, zap_cadastro, zap_entrada, zap_erros, zap_saude
from tests.zap_apoio import (  # noqa: F401  (fixtures: zap)
    PNID,
    T0,
    cadastrar,
    corpo,
    gravar_corpo,
    processar,
    zap,
)

URL = "/api/atendimento/zap"
PODE_TUDO = {"atendimento": {"view": True, "edit": True, "delete": True}}
MIGRATION = Path(__file__).resolve().parents[1] / "alembic/versions/0591_zap_bloqueio_pausa.py"
FRASE_BLOQUEIO = "A Meta restringiu a conta do WhatsApp (disabled_update)"


@pytest.fixture
def cadastro(zap, monkeypatch):
    """A chave da tela LIGADA (nasce desligada)."""
    monkeypatch.setattr(zap.settings, "atendimento_zap_cadastro_ativo", True)
    monkeypatch.setattr(zap.settings, "atendimento_usuarios", "")
    return zap


@pytest_asyncio.fixture
async def admin(make_user, auth_as) -> User:
    u = await make_user(permissions=PODE_TUDO, role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _mudar(db, numero_id, **valores) -> None:
    await db.execute(
        update(AtendimentoZapNumero).where(AtendimentoZapNumero.id == numero_id).values(**valores)
    )
    await db.commit()


async def _ler(db, numero_id) -> AtendimentoZapNumero:
    return await db.get(AtendimentoZapNumero, numero_id, populate_existing=True)


async def _aviso(app, evento: str, *, estado: str | None = None, horas: float = 0) -> None:
    """O `account_update` da Meta como ele chega: `event` e, no bloqueio/devolução, `ban_info`."""
    c = corpo("account_update", valor=evento, ts=T0 + timedelta(hours=horas))
    valor = c["entry"][0]["changes"][0]["value"]
    if evento == "ACCOUNT_VIOLATION":
        valor["violation_info"] = {"violation_type": "SCAM"}
    if estado:
        valor["ban_info"] = {"waba_ban_state": estado}
    await gravar_corpo(c, app=app)
    await processar()


async def _bloquear(app, horas: float = 0) -> None:
    """Os DOIS avisos seguidos do bloqueio real (08/11, 20/11 e 01/12/2026)."""
    await _aviso(app, "ACCOUNT_VIOLATION", horas=horas)
    await _aviso(app, "DISABLED_UPDATE", estado="DISABLE", horas=horas + 0.001)


async def _devolver(app, horas: float) -> None:
    await _aviso(app, "DISABLED_UPDATE", estado="REINSTATE", horas=horas)


# ═══════════════ o bloqueio pausa; a devolução não religa ═════════════════


async def test_bloqueio_pausa_o_numero_que_mandava_e_a_devolucao_nao_religa(db, zap):
    app, conta, numero = await cadastrar(db)
    await _mudar(db, numero.id, etapa="ativo", envio_ligado=True)

    await _bloquear(app)
    n = await _ler(db, numero.id)
    assert (n.envio_ligado, n.saude_status) == (False, "restrito")
    marca = n.saude[zap_erros.CHAVE_PAUSADO_PELA_META]
    assert marca["origem"] == zap_erros.ORIGEM_CONTA and marca["code"] is None
    # O 2º aviso (DISABLED_UPDATE) não troca a hora do 1º: é o mesmo bloqueio.
    assert marca["evento"] == "disabled_update"
    assert zap_cadastro._data(marca["em"]) is not None
    assert n.ultimo_erro == FRASE_BLOQUEIO and n.ultimo_erro_code is None
    assert zap_erros.pausa_da_conta(n.saude, n.saude_status) == (
        zap_erros.PAUSA_BLOQUEIO,
        marca["em"],
    )
    # Quem tenta responder lê que foi a Meta — não "pausado no DaVinci".
    assert enviar._motivo_numero_pausado(n) == enviar.MOTIVO_ZAP_CONTA_BLOQUEADA
    c = await db.get(AtendimentoZapConta, conta.id, populate_existing=True)
    assert c.ultimo_erro == FRASE_BLOQUEIO

    await _devolver(app, horas=2)
    n = await _ler(db, numero.id)
    # Devolvida: sai do restrito, o erro do bloqueio some — e o envio CONTINUA pausado.
    assert (n.envio_ligado, n.saude_status) == (False, "ok")
    assert (n.ultimo_erro, n.ultimo_erro_code, n.ultimo_erro_em) == (None, None, None)
    assert "restricao" not in n.saude and zap_erros.CHAVE_PAUSADO_PELA_META not in n.saude
    retido = n.saude[zap_erros.CHAVE_RETIDO]
    assert retido["pausado_em"] == marca["em"]
    assert zap_erros.pausa_da_conta(n.saude, n.saude_status) == (
        zap_erros.PAUSA_DEVOLVIDA,
        retido["em"],
    )
    assert enviar._motivo_numero_pausado(n) == enviar.MOTIVO_ZAP_CONTA_DEVOLVIDA
    c = await db.get(AtendimentoZapConta, conta.id, populate_existing=True)
    assert (c.ultimo_erro, c.ultimo_erro_em) == (None, None)
    canal = await db.get(AtendimentoCanal, n.canal_id, populate_existing=True)
    assert canal.status == "ok"

    # A mensagem do cliente que chega depois não religa nada.
    await gravar_corpo(corpo("texto", wamid="wamid.DEPOIS"), app=app)
    await processar()
    n = await _ler(db, numero.id)
    assert n.envio_ligado is False and zap_erros.CHAVE_RETIDO in n.saude

    # Bloqueada DE NOVO enquanto esperava o administrador: volta a ser bloqueio.
    await _bloquear(app, horas=3)
    n = await _ler(db, numero.id)
    assert (n.envio_ligado, n.saude_status) == (False, "restrito")
    assert zap_erros.CHAVE_RETIDO not in n.saude
    assert zap_erros.pausa_da_conta(n.saude, n.saude_status)[0] == zap_erros.PAUSA_BLOQUEIO


async def test_aviso_restritivo_que_nao_e_o_bloqueio_nao_pausa(db, zap):
    """Restrição parcial, violação sem bloqueio e bloqueio AGENDADO marcam o número como
    antes, mas não param o envio: a Meta ainda entrega a resposta ao cliente."""
    app, _, numero = await cadastrar(db)
    await _mudar(db, numero.id, etapa="ativo", envio_ligado=True)
    avisos = (
        ("ACCOUNT_RESTRICTION", None),
        ("ACCOUNT_VIOLATION", None),
        ("DISABLED_UPDATE", "SCHEDULE_FOR_DISABLE"),
    )
    for i, (evento, estado) in enumerate(avisos):
        await _aviso(app, evento, estado=estado, horas=i)
        n = await _ler(db, numero.id)
        assert (n.envio_ligado, n.saude_status) == (True, "restrito"), evento
        assert zap_erros.CHAVE_PAUSADO_PELA_META not in n.saude, evento
        assert zap_erros.pausa_da_conta(n.saude, n.saude_status) is None
        # O alarme não diz "pausado" do que não pausou.
        (a,) = [
            x
            for x in zap_saude._alertas_do_numero(n, datetime.now(UTC))
            if x.codigo == zap_saude.A_RESTRITO
        ]
        assert "continua LIGADO" in a.frase
    # O bloqueio de verdade, depois: aí pausa.
    await _aviso(app, "DISABLED_UPDATE", estado="DISABLE", horas=5)
    n = await _ler(db, numero.id)
    assert n.envio_ligado is False
    assert zap_erros.pausa_da_conta(n.saude, n.saude_status)[0] == zap_erros.PAUSA_BLOQUEIO


async def test_devolucao_trata_o_numero_que_saiu_de_restrito_no_meio(db, zap):
    """Um 133010 da Meta no meio do bloqueio põe `erro`: a marca do bloqueio não fica para trás."""
    app, _, numero = await cadastrar(db)
    await _mudar(db, numero.id, etapa="ativo", envio_ligado=True)
    await _bloquear(app)
    assert await zap_erros.aplicar_efeito(
        db,
        zap_erros.EFEITO_ERRO_NUMERO,
        numero_id=numero.id,
        code=133010,
        origem="api",
        agora=datetime.now(UTC),
    )
    await db.commit()
    n = await _ler(db, numero.id)
    assert n.saude_status == "erro"
    # Ainda bloqueada: a frase é a do bloqueio, nunca "não sabemos se saiu".
    assert enviar._motivo_numero_pausado(n) == enviar.MOTIVO_ZAP_CONTA_BLOQUEADA
    await _devolver(app, horas=2)
    n = await _ler(db, numero.id)
    assert (n.envio_ligado, n.saude_status) == (False, "erro")
    assert zap_erros.CHAVE_PAUSADO_PELA_META not in n.saude and "restricao" not in n.saude
    assert zap_erros.pausa_da_conta(n.saude, n.saude_status)[0] == zap_erros.PAUSA_DEVOLVIDA


async def test_numero_que_uma_pessoa_pausou_nao_vira_pausa_da_meta(db, zap):
    """Pausado na tela ANTES do bloqueio: continua sendo pausa de pessoa, antes e depois."""
    app, _, numero = await cadastrar(db)
    await _mudar(db, numero.id, etapa="ativo", envio_ligado=False)
    await _bloquear(app)
    n = await _ler(db, numero.id)
    assert n.saude_status == "restrito" and n.envio_ligado is False
    assert zap_erros.CHAVE_PAUSADO_PELA_META not in n.saude
    assert zap_erros.pausa_da_conta(n.saude, n.saude_status) is None
    await _devolver(app, horas=2)
    n = await _ler(db, numero.id)
    assert n.saude_status == "ok" and zap_erros.CHAVE_RETIDO not in n.saude
    assert enviar._motivo_numero_pausado(n) == enviar.MOTIVO_ZAP_NUMERO_PAUSADO


async def test_devolucao_limpa_so_a_frase_do_bloqueio(db, zap):
    """O erro de OUTRA coisa gravado por cima do bloqueio fica depois da devolução."""
    app, _, numero = await cadastrar(db)
    await _mudar(db, numero.id, etapa="ativo", envio_ligado=True)
    await _bloquear(app)
    await gravar_corpo(corpo("erros"), app=app)  # o 131000 do número
    await processar()
    n = await _ler(db, numero.id)
    assert n.ultimo_erro_code == 131000
    await _devolver(app, horas=2)
    n = await _ler(db, numero.id)
    assert n.saude_status == "ok" and n.ultimo_erro_code == 131000
    assert "131000" in n.ultimo_erro


async def test_administrador_que_ligou_durante_o_bloqueio_fica_ligado_na_devolucao(db, zap):
    """Decisão de gente vale: religado à mão durante o bloqueio, a devolução não pausa."""
    app, _, numero = await cadastrar(db)
    await _mudar(db, numero.id, etapa="ativo", envio_ligado=True)
    await _bloquear(app)
    await _mudar(db, numero.id, envio_ligado=True)
    await _devolver(app, horas=2)
    n = await _ler(db, numero.id)
    assert (n.envio_ligado, n.saude_status) == (True, "ok")
    assert zap_erros.CHAVE_RETIDO not in n.saude
    assert zap_erros.CHAVE_PAUSADO_PELA_META not in n.saude


def test_a_frase_da_recusa_por_tipo_de_pausa():
    n = AtendimentoZapNumero(phone_number_id=PNID, saude_status="ok", saude={})
    assert enviar._motivo_numero_pausado(n) == enviar.MOTIVO_ZAP_NUMERO_PAUSADO
    # A pausa de sempre (o código da Meta na resposta do envio) segue com a frase dela.
    n.saude_status = "erro"
    n.saude = {zap_erros.CHAVE_PAUSADO_PELA_META: {"code": 131042, "em": "x", "origem": "api"}}
    assert "pausado por aviso da Meta" in enviar._motivo_numero_pausado(n)
    assert zap_erros.pausa_da_conta(n.saude, n.saude_status) is None
    # O erro novo da Meta depois de uma devolução manda (a marca da espera não esconde).
    n.saude = {**n.saude, zap_erros.CHAVE_RETIDO: {"em": "2026-12-08T12:00:00+00:00"}}
    assert "pausado por aviso da Meta" in enviar._motivo_numero_pausado(n)
    # A marca do bloqueio (sem código) nunca vira "não sabemos se saiu".
    marca = {"code": None, "em": "x", "origem": zap_erros.ORIGEM_CONTA}
    for status in ("restrito", "erro"):
        n.saude_status, n.saude = status, {zap_erros.CHAVE_PAUSADO_PELA_META: marca}
        assert enviar._motivo_numero_pausado(n) == enviar.MOTIVO_ZAP_CONTA_BLOQUEADA
    n.saude_status = "ok"
    assert enviar._motivo_numero_pausado(n) == enviar.MOTIVO_ZAP_NUMERO_PAUSADO
    for frase in (enviar.MOTIVO_ZAP_CONTA_BLOQUEADA, enviar.MOTIVO_ZAP_CONTA_DEVOLVIDA):
        # M-731: os números moram em Cadastros › Atendimento › Zap.
        assert "Cadastros › Atendimento › Zap" in frase and "administrador" in frase


async def test_erro_de_pausa_da_meta_depois_da_devolucao_troca_a_marca(db, zap):
    """O 131042 (pagamento) num número que esperava o administrador: a pausa passa a ser dele."""
    _app, _, numero = await cadastrar(db)
    await _mudar(
        db,
        numero.id,
        etapa="ativo",
        envio_ligado=False,
        saude={zap_erros.CHAVE_RETIDO: {"em": "2026-12-08T12:00:00+00:00"}},
    )
    assert await zap_erros.aplicar_efeito(
        db,
        zap_erros.EFEITO_PAUSAR_PAGAMENTO,
        numero_id=numero.id,
        code=131042,
        origem="api",
        agora=datetime.now(UTC),
    )
    await db.commit()
    n = await _ler(db, numero.id)
    assert zap_erros.CHAVE_RETIDO not in n.saude
    assert n.saude[zap_erros.CHAVE_PAUSADO_PELA_META]["code"] == 131042


# ═══════════════ a tela: a nota, o religar e o aviso no sino ══════════════


async def test_a_tela_diz_por_que_esta_pausado_e_religar_tira_a_espera(client, cadastro, db, admin):
    app, _, numero = await cadastrar(db)
    await _mudar(db, numero.id, etapa="ativo", envio_ligado=True)

    async def _linha() -> dict:
        tela = (await client.get(f"{URL}/numeros")).json()
        return next(x for x in tela["numeros"] if x["id"] == str(numero.id))

    n = await _linha()
    assert (n["envio_ligado"], n["envio_pausa"], n["envio_pausa_em"]) == (True, None, None)
    await _bloquear(app)
    n = await _linha()
    assert (n["envio_ligado"], n["envio_pausa"]) == (False, "bloqueio")
    assert n["envio_pausa_em"] and n["conexao"]["codigo"] == "restrito"
    await _devolver(app, horas=2)
    n = await _linha()
    assert (n["envio_ligado"], n["envio_pausa"], n["ultimo_erro"]) == (False, "devolvida", None)
    assert n["envio_pausa_em"]
    # O administrador religa na coluna Envio: a espera acaba.
    r = await client.patch(f"{URL}/numeros/{numero.id}", json={"envio_ligado": True})
    assert r.status_code == 200, r.text
    assert (r.json()["envio_ligado"], r.json()["envio_pausa"]) == (True, None)
    linha = await _ler(db, numero.id)
    assert zap_erros.CHAVE_RETIDO not in linha.saude
    # Pausar de novo (pessoa) não ressuscita a nota da Meta.
    r = await client.post(f"{URL}/numeros/{numero.id}/pausar")
    assert r.status_code == 200, r.text
    assert (await _linha())["envio_pausa"] is None

    # Bloqueada de novo; o administrador religa DURANTE o bloqueio e depois pausa: é
    # pausa de pessoa (sem nota da Meta), e a devolução não cria espera nenhuma.
    await _mudar(db, numero.id, envio_ligado=True)
    await _bloquear(app, horas=4)
    assert (await _linha())["envio_pausa"] == "bloqueio"
    r = await client.patch(f"{URL}/numeros/{numero.id}", json={"envio_ligado": True})
    assert r.status_code == 200, r.text
    linha = await _ler(db, numero.id)
    assert zap_erros.CHAVE_PAUSADO_PELA_META not in linha.saude
    r = await client.post(f"{URL}/numeros/{numero.id}/pausar")
    assert r.status_code == 200, r.text
    assert (await _linha())["envio_pausa"] is None
    await _devolver(app, horas=6)
    n = await _linha()
    assert (n["envio_ligado"], n["envio_pausa"]) == (False, None)


def test_alarme_do_restrito_e_o_aviso_da_devolucao():
    agora = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
    n = AtendimentoZapNumero(
        phone_number_id=PNID,
        nome_na_barra="Salloja",
        etapa="ativo",
        envio_ligado=False,
        saude_status="restrito",
        saude={"restricao": FRASE_BLOQUEIO},
    )
    (a,) = [x for x in zap_saude._alertas_do_numero(n, agora) if x.codigo == zap_saude.A_RESTRITO]
    assert "O envio foi pausado" in a.frase
    # O alarme não diz "pausado" do número que segue ligado.
    n.envio_ligado = True
    (a,) = [x for x in zap_saude._alertas_do_numero(n, agora) if x.codigo == zap_saude.A_RESTRITO]
    assert "continua LIGADO" in a.frase and "foi pausado" not in a.frase

    # Devolvida há 2 h: aviso no sino, com a hora de São Paulo (12:00 UTC = 09:00).
    n.envio_ligado, n.saude_status = False, "ok"
    n.saude = {zap_erros.CHAVE_RETIDO: {"em": "2026-12-08T12:00:00+00:00"}}
    (a,) = zap_saude._alertas_do_numero(n, agora)
    assert (a.codigo, a.nivel) == (zap_saude.A_DEVOLVIDA, zap_saude.AVISO)
    assert "Salloja" in a.frase and "08/12 às 09:00" in a.frase and "religar" in a.frase
    assert zap_saude.A_DEVOLVIDA in zap_saude._TITULOS
    # Depois de 72 h o sino para (a nota na tela continua); religado, some na hora.
    assert zap_saude._alertas_do_numero(n, agora + timedelta(hours=72)) == []
    n.envio_ligado = True
    assert zap_saude._alertas_do_numero(n, agora) == []


# ═══════════════ fora da API por escolha (a Vita) ═════════════════════════


def test_fora_da_api_o_texto_e_a_pill_dependem_da_etapa():
    agora = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
    conta = AtendimentoZapConta(waba_id="1", status="ok")
    n = AtendimentoZapNumero(
        phone_number_id=PNID,
        etapa="preparando",
        saude_status="novo",
        saude={"plataforma": "NOT_APPLICABLE", "status_meta": "PENDING"},
    )
    # Preparando (a Vita, no celular de alguém): nada de "Registrar" nem de PIN.
    for etapa in ("preparando", "aguardando_duoke", "pausado", "desligado"):
        n.etapa = etapa
        ((codigo, frase),) = zap_cadastro.problemas_do_numero(n)
        assert codigo == zap_cadastro.P_NAO_REGISTRADO
        assert frase == zap_cadastro.FRASE_FORA_DA_API, etapa
        assert "PIN" not in frase and "Registrar" not in frase
        assert "aplicativo do celular" in frase and "Migrando" in frase
        assert zap_saude.conexao(n, conta, None, 0, agora)[0] == "fora_da_api"
        assert zap_cadastro.frase_do_teste(n, []).startswith(
            "A Meta respondeu, mas: este número não"
        )
    # No dia da troca e nas etapas que mandam, é coisa a consertar com o Registrar.
    for etapa in ("migrando", "teste", "ativo"):
        n.etapa = etapa
        ((_, frase),) = zap_cadastro.problemas_do_numero(n)
        assert frase == zap_cadastro.FRASE_NAO_REGISTRADO and "PIN de 6 dígitos" in frase
        assert zap_saude.conexao(n, conta, None, 0, agora)[0] == "nao_registrado"
    # O número que JÁ foi atendido aqui e caiu da API (Pausado): segue vermelho.
    n.etapa, n.migrado_em = "pausado", agora - timedelta(days=30)
    assert not zap_cadastro.fora_da_api_por_escolha(n)
    assert zap_saude.conexao(n, conta, None, 0, agora)[0] == "nao_registrado"
    n.migrado_em = None
    n.saude = {**n.saude, "registrado_em": "2026-11-05T12:00:00+00:00"}
    assert not zap_cadastro.fora_da_api_por_escolha(n)
    # Na API, nem um nem outro.
    n.saude = {"plataforma": "CLOUD_API"}
    assert zap_cadastro.problemas_do_numero(n) == []
    assert not zap_cadastro.fora_da_api_por_escolha(n)


# ═══════════════ a migration 0591 ═════════════════════════════════════════


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0591", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0591_depois_da_0590_e_uma_ponta_so():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    raiz = Path(__file__).resolve().parents[1]
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0591_zap_bloqueio_pausa",
        "0590_devolucao_novo_campos",
    )
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    (ponta,) = script.get_heads()
    assert mod.revision in {r.revision for r in script.iterate_revisions(ponta, "base")}
    # Os textos copiados na migration são os do código.
    assert mod.FRASE == zap_entrada._FRASE_RESTRICAO_PADRAO
    assert (mod.MARCA, mod.ORIGEM) == (zap_erros.CHAVE_PAUSADO_PELA_META, zap_erros.ORIGEM_CONTA)
    assert "%" not in mod.FRASE and "_" not in mod.FRASE


async def _passo(db, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def test_migration_0591_limpa_o_erro_velho_e_pausa_o_bloqueado(db, zap):
    mod = _carregar()
    quando = datetime(2026, 12, 1, 13, 19, 38, tzinfo=UTC)
    restricao = {"restricao": FRASE_BLOQUEIO, "restricao_em": quando.isoformat()}
    casos = {
        # Devolvido em 25/11 com a frase velha (Dream 2, Locafacil): o erro sai, o envio fica.
        "devolvido": {
            "saude_status": "ok",
            "envio_ligado": True,
            "ultimo_erro": FRASE_BLOQUEIO,
            "ultimo_erro_em": quando,
            "saude": {},
        },
        # Erro de outra coisa: fica.
        "outro_erro": {
            "saude_status": "ok",
            "envio_ligado": True,
            "ultimo_erro": "A Meta avisou um erro neste número (código 131000): x",
            "ultimo_erro_code": 131000,
            "ultimo_erro_em": quando,
            "saude": {},
        },
        # Bloqueado agora e "ligado" (Salloja, site uranyx): pausa, com a marca.
        "bloqueado": {
            "saude_status": "restrito",
            "envio_ligado": True,
            "ultimo_erro": FRASE_BLOQUEIO,
            "ultimo_erro_em": quando,
            "saude": dict(restricao),
        },
        # Restrito por um código do envio (368), sem a frase do bloqueio da conta: fica.
        "restrito_por_codigo": {
            "saude_status": "restrito",
            "envio_ligado": True,
            "saude": {"restricao": "A Meta restringiu este número por um tempo."},
        },
        # Bloqueado que uma pessoa já tinha pausado: continua sem marca.
        "pausado_por_pessoa": {
            "saude_status": "restrito",
            "envio_ligado": False,
            "saude": dict(restricao),
        },
    }
    ids = {}
    for i, (nome, valores) in enumerate(casos.items()):
        _a, _c, numero = await cadastrar(
            db, pnid=f"93000000000010{i}", display=f"+55 11 90000-010{i}", nome_na_barra=nome
        )
        await _mudar(db, numero.id, etapa="ativo", **valores)
        ids[nome] = numero.id

    async def estado() -> dict:
        out = {}
        for nome, numero_id in ids.items():
            n = await _ler(db, numero_id)
            out[nome] = (n.envio_ligado, n.saude_status, n.ultimo_erro, n.ultimo_erro_code, n.saude)
        return out

    antes = await estado()
    mod.SCHEMA = Base.metadata.schema
    try:
        await _passo(db, mod, "upgrade")
        depois = await estado()
        assert depois["devolvido"] == (True, "ok", None, None, {})
        assert (await _ler(db, ids["devolvido"])).ultimo_erro_em is None
        assert depois["outro_erro"] == antes["outro_erro"]
        ligado, status, erro, _code, saude = depois["bloqueado"]
        # O "Último erro" do bloqueado continua (ele ESTÁ bloqueado).
        assert (ligado, status, erro) == (False, "restrito", FRASE_BLOQUEIO)
        assert saude[mod.MARCA] == {
            "code": None,
            "em": quando.isoformat(),
            "origem": mod.ORIGEM,
        }
        assert saude["restricao"] == FRASE_BLOQUEIO
        # O código lê a marca da migration como a dele: bloqueio, e a devolução segura o envio.
        n = await _ler(db, ids["bloqueado"])
        assert zap_erros.pausa_da_conta(n.saude, n.saude_status) == (
            zap_erros.PAUSA_BLOQUEIO,
            quando.isoformat(),
        )
        assert depois["restrito_por_codigo"] == antes["restrito_por_codigo"]
        assert depois["pausado_por_pessoa"] == antes["pausado_por_pessoa"]
        # De novo não muda mais nada, e o downgrade é vazio.
        await _passo(db, mod, "upgrade")
        await _passo(db, mod, "downgrade")
        assert await estado() == depois
    finally:
        mod.SCHEMA = "davinci"
