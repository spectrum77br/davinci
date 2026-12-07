"""Flex vendendo sem peça no local (07/12/2026 — pedido Shopee 26120798GXWGPP
da Victor Mei, Entrega Direta, sem peça em São Bernardo).

  A) pedido Flex com o aviso "o .sp não cobre": o Flex do anúncio que vendeu
     é desligado na hora, pela escrita do motor, uma vez por pedido (em
     observar só registra; nunca liga);
  B) aviso no Threema (Cadastro, `logistica.flex_sem_sp`), uma vez por pedido;
  C) desligar que falhou num anúncio ativo não espera crescendo, e DESLIGAR
     não tem teto por rodada (o mais perigoso primeiro; LIGAR mantém o teto);
  D) passe rápido da Shopee: só lê o que a regra não quer ligado e só desliga;
  E) a conta do ML que sai da cidade do local é descoberta de 30 em 30 min.

Nenhuma chamada externa: os clientes falsos de tests/test_flex_motor e um
Threema falso.
"""

# Os cenários `mundo`/`shopee` vêm de tests/test_flex_motor: o pytest pega a
# fixture importada pelo nome do parâmetro (o F811 é esse uso).
# ruff: noqa: F811
from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
import respx
from arq.cron import next_cron
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import worker
from app.config import get_settings
from app.models import (
    BlingOrder,
    FlexAnuncioEstado,
    FlexLog,
    FlexPedido,
    Integration,
    IntegrationPlatform,
)
from app.services import (
    flex_envio,
    flex_local,
    flex_motor,
    flex_venda,
    marketplace_shipment_check,
    threema_envios,
)
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.marketplaces import flex_api
from app.services.marketplaces.flex_api import AssinaturaFlex, ResultadoFlex
from app.services.marketplaces.shopee import ShopeeClient
from app.services.threema_catalogo import CATALOGO, K
from tests.test_flex_motor import (  # noqa: F401 — fixtures
    ORIGEM_PIRACICABA,
    _estados,
    mundo,
    shopee,
)

BLING_ID = 27633405669
NUMERO = "312990"
ALERTA = (
    "O .sp não cobre este pedido Flex e ele NÃO foi trocado de lote: "
    "b009: o b009.sp não existe ativo no Bling"
)
NA_FILA = (
    "Pedido Flex reconhecido depois de entrar na fila da NF e ele NÃO foi trocado de lote: "
    "a planilha da NF já saiu com o lote antigo — troque o item para o .sp à mão e refaça a NF"
)


@pytest.fixture
def threema_falso(monkeypatch):
    """`threema_envios.enviar` falso: guarda (chave, texto) e "manda" a 2."""
    enviados: list[tuple[str, str]] = []
    resposta: dict = {"sent": ["ECHOECHO", "ABCDEFGH"], "failed": [], "via": "legado"}

    async def _enviar(chave, texto, **_kw):
        enviados.append((chave, texto))
        if isinstance(resposta.get("erro"), Exception):
            raise resposta["erro"]
        return {"motivo": None, **resposta}

    monkeypatch.setattr(threema_envios, "enviar", _enviar)
    return {"enviados": enviados, "resposta": resposta}


async def _pedido(
    db: AsyncSession,
    *,
    integration_id,
    plataforma: str,
    codigo: str = "b009",
    alerta: str = ALERTA,
    situacao: str = "6",
    prazo: datetime | None = None,
    anuncios: list[str] | None = None,
) -> None:
    db.add(
        BlingOrder(
            numero=NUMERO,
            bling_id=BLING_ID,
            loja="1",
            item_index=0,
            item_codigo=codigo,
            item_quantidade=1,
            situacao=situacao,
            data=datetime.now(UTC),
        )
    )
    db.add(
        FlexPedido(
            bling_id=BLING_ID,
            plataforma=plataforma,
            integration_id=integration_id,
            numeroloja="26120798GXWGPP",
            envio_tipo="90022" if plataforma == "shopee" else "self_service",
            prazo=prazo or datetime.now(UTC) + timedelta(hours=3),
            no_sp=False,
            alerta=alerta,
            anuncios=anuncios,
        )
    )
    await db.commit()


async def _trilha_do_pedido(db: AsyncSession) -> list[tuple[str, str, str | None]]:
    db.expire_all()
    rows = await db.execute(
        select(FlexLog.acao, FlexLog.resultado, FlexLog.external_id)
        .where(FlexLog.bling_id == BLING_ID)
        .order_by(FlexLog.id)
    )
    return [tuple(r) for r in rows.all()]


async def _conta_shopee(db: AsyncSession) -> uuid.UUID:
    return (
        await db.execute(
            select(Integration.id).where(Integration.platform == IntegrationPlatform.SHOPEE)
        )
    ).scalar_one()


# ---- textos (puros) ----------------------------------------------------------------------


def test_por_que_tira_o_comeco_fixo_do_aviso():
    assert flex_venda.por_que(ALERTA) == "b009: o b009.sp não existe ativo no Bling"
    assert flex_venda.por_que("outra coisa") == "outra coisa"
    assert flex_venda.eh_sem_peca(ALERTA) is True
    assert flex_venda.eh_sem_peca(NA_FILA) is False
    assert flex_venda.eh_sem_peca(None) is False


def test_prazo_em_horario_de_brasilia():
    agora = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)  # 12:00 em Brasília
    assert flex_venda.prazo_txt(datetime(2026, 12, 8, 2, 59, tzinfo=UTC), agora) == (
        "hoje até 23:59"
    )
    assert flex_venda.prazo_txt(datetime(2026, 12, 8, 17, 0, tzinfo=UTC), agora) == (
        "amanhã até 14:00"
    )
    assert flex_venda.prazo_txt(datetime(2026, 12, 10, 2, 59, tzinfo=UTC), agora) == (
        "09/12 até 23:59"
    )
    assert "vencido" in flex_venda.prazo_txt(datetime(2026, 12, 5, 12, tzinfo=UTC), agora)
    assert flex_venda.prazo_txt(None, agora) == "não lido"


def test_texto_do_aviso_curto_com_o_que_decidir():
    p = flex_venda.PedidoSemPeca(
        bling_id=BLING_ID,
        numero=NUMERO,
        plataforma="shopee",
        integration_id=uuid.uuid4(),
        conta="Victor Mei",
        numeroloja="26120798GXWGPP",
        skus=("dg1032.pi+a003.pi",),
        alerta=(
            "O .sp não cobre este pedido Flex e ele NÃO foi trocado de lote: "
            "dg1032.pi+a003.pi: o dg1032.sp+a003.sp não existe ativo no Bling"
        ),
        prazo=datetime(2026, 12, 8, 2, 59, 58, tzinfo=UTC),
    )
    linhas = [flex_venda.Desligar("58204977306", "ok")]
    texto = flex_venda.texto_aviso(
        p,
        linhas,
        local=flex_local.LocalFlex("São Bernardo do Campo", "sp"),
        agora=datetime(2026, 12, 7, 5, tzinfo=UTC),
    )
    assert texto.splitlines() == [
        "DaVinci — Flex: pedido SEM peça em SP",
        "Pedido 312990 · Shopee Victor Mei 26120798GXWGPP",
        "SKU: dg1032.pi+a003.pi",
        "Por quê: dg1032.pi+a003.pi: o dg1032.sp+a003.sp não existe ativo no Bling",
        "Prazo: hoje até 23:59",
        "O aparelho não está em SP: decidir enviar de outro estoque ou cancelar.",
        "Anúncio: Flex do anúncio 58204977306 desligado agora.",
    ]


def test_texto_do_anuncio_para_cada_resultado():
    t = flex_venda.anuncios_txt
    # Revisão de 07/12/2026: "pendente" = a Shopee aceitou e AINDA MOSTRA
    # ligado (no caso de hoje, 3 h vendendo) — nunca "desligado".
    pendente = t([flex_venda.Desligar("1", "pendente")])
    assert "AINDA MOSTRA LIGADO" in pendente and "desligue à mão" in pendente
    assert "desligado" not in pendente
    ocupado = t([flex_venda.Desligar("1", "ocupado")])
    assert "ainda está tentando" in ocupado and "desligado" not in ocupado
    assert "NÃO deu para desligar" in t([flex_venda.Desligar("1", "erro", erro="500 x")])
    assert "desligue à mão" in t(
        [flex_venda.Desligar("1", "simulado", motivo="... : modo observar: não escreve")]
    )
    assert "nenhum anúncio" in t(
        [flex_venda.Desligar(None, "ignorado", motivo="x: nenhum anúncio vivo da conta")]
    )
    assert "à mão" in t([])


def test_desligar_do_pedido_conta_por_anuncio():
    """Revisão de 07/12/2026: o "ok" de um anúncio não encerra o pedido — o
    outro anúncio, sem linha (ficou ocupado) ou só com erro, volta."""

    def linha(ext, resultado):
        return FlexLog(acao="desligar", modo="ativo", resultado=resultado, external_id=ext)

    r = flex_venda.resolvidos
    assert r([]) == set()
    assert r([linha("A", "erro")]) == set()
    assert r([linha("A", "erro"), linha("A", "ok")]) == {"A"}
    assert r([linha("B", "ok")]) == {"B"}  # o A (sem linha) não está resolvido
    assert r([linha("A", "simulado"), linha("B", "pendente"), linha("C", "ignorado")]) == {
        "A",
        "B",
        "C",
    }
    assert r([linha("A", "erro")] * flex_venda.TENTATIVAS_DESLIGAR) == {"A"}
    assert r([linha(None, "ignorado")]) == {None}


def test_envio_do_threema_no_cadastro():
    d = CATALOGO[K.LOGISTICA_FLEX_SEM_SP]
    assert (d.painel, d.aba, d.remetente, d.fatia, d.migrado) == (
        "Logística",
        "Flex",
        "logistica",
        "F1",
        True,
    )
    # Quem recebe enquanto o Cadastro não tem a linha: o grupo do sem estoque.
    assert d.legado.envs == ("nf_sem_estoque_threema_recipients",)


# ---- A + B: o pedido Flex sem peça --------------------------------------------------------


@pytest.mark.asyncio
async def test_shopee_desliga_na_hora_e_avisa_uma_vez(
    db, mundo, shopee, threema_falso, monkeypatch
):
    await flex_motor.rodar_motor()  # observar: a loja é conferida, o 777 lido ligado
    monkeypatch.setattr(mundo["cfg"], "flex_modo", "ativo")
    monkeypatch.setattr(mundo["cfg"], "flex_shopee_escrita", True)
    conta = await _conta_shopee(db)
    await _pedido(db, integration_id=conta, plataforma="shopee")

    resumo = await flex_venda.tratar()
    assert (resumo["pedidos"], resumo["desligar"], resumo["avisados"]) == (1, 1, 1)
    # A Entrega Direta do anúncio que vendeu saiu, com a lista completa.
    assert len(shopee.escritas) == 1
    item, payload = shopee.escritas[0][1]
    assert item == "777"
    assert {"logistic_id": 90022, "enabled": False, "is_free": False} in payload
    est = (await _estados(db))["777"]
    assert est.observado == "desligado"
    assert "pedido 312990" in est.motivo
    assert await _trilha_do_pedido(db) == [
        ("desligar", "ok", "777"),
        ("pedido_sem_sp", "ok", None),
    ]
    ((chave, texto),) = threema_falso["enviados"]
    assert chave == K.LOGISTICA_FLEX_SEM_SP
    assert "Pedido 312990 · Shopee loja 26120798GXWGPP" in texto
    assert "SKU: b009" in texto
    assert "Por quê: b009: o b009.sp não existe ativo no Bling" in texto
    assert "decidir enviar de outro estoque ou cancelar" in texto
    assert "Flex do anúncio 777 desligado agora" in texto

    # As passadas seguintes não repetem nem o desligar nem o aviso.
    for _ in range(3):
        resumo = await flex_venda.tratar()
        assert (resumo["desligar"], resumo["avisados"]) == (0, 0)
    assert len(shopee.escritas) == 1
    assert len(threema_falso["enviados"]) == 1
    assert len(await _trilha_do_pedido(db)) == 2


@pytest.mark.asyncio
async def test_desliga_mesmo_com_o_banco_dizendo_desligado(
    db, mundo, shopee, threema_falso, monkeypatch
):
    """O caso de 07/12: o estado gravado dizia desligado (a Shopee ainda
    confirmando) e a Entrega Direta estava ligada para o cliente. A venda
    desliga sem confiar no banco — a Shopee é lida antes de escrever."""
    await flex_motor.rodar_motor()
    await db.execute(
        text(
            "UPDATE flex_anuncio_estado SET observado = 'desligado',"
            " proxima_tentativa = now() + interval '2 hours' WHERE external_id = '777'"
        )
    )
    await db.commit()
    monkeypatch.setattr(mundo["cfg"], "flex_modo", "ativo")
    monkeypatch.setattr(mundo["cfg"], "flex_shopee_escrita", True)
    await _pedido(db, integration_id=await _conta_shopee(db), plataforma="shopee")
    await flex_venda.tratar()
    assert len(shopee.escritas) == 1
    assert (await _estados(db))["777"].proxima_tentativa is None


@pytest.mark.asyncio
async def test_ml_desliga_o_anuncio_do_pedido(db, mundo, threema_falso, monkeypatch):
    ml = mundo["ml"]
    await flex_motor.rodar_motor()  # observar: assinatura e origem da conta lidas
    monkeypatch.setattr(mundo["cfg"], "flex_modo", "piloto")
    ml.chamadas.clear()
    await _pedido(db, integration_id=mundo["conta_id"], plataforma="ml")
    await flex_venda.tratar()
    assert ml.escritas == [("desligar", "MLB9")]
    assert ml.estado["MLB9"] is False
    assert ("ligar", "MLB9") not in ml.chamadas
    assert [(a, r, e) for a, r, e in await _trilha_do_pedido(db)][0] == ("desligar", "ok", "MLB9")


@pytest.mark.asyncio
async def test_em_observar_so_registra_e_avisa(db, mundo, shopee, threema_falso):
    await flex_motor.rodar_motor()
    await _pedido(db, integration_id=await _conta_shopee(db), plataforma="shopee")
    await flex_venda.tratar()
    await flex_venda.tratar()
    assert shopee.escritas == []
    assert await _trilha_do_pedido(db) == [
        ("desligar", "simulado", "777"),
        ("pedido_sem_sp", "ok", None),
    ]
    ((_chave, texto),) = threema_falso["enviados"]
    assert "o sistema não desligou o anúncio 777 (modo observar" in texto


@pytest.mark.asyncio
async def test_pedido_na_fila_da_nf_ou_fechado_nao_mexe(db, mundo, shopee, threema_falso):
    await flex_motor.rodar_motor()
    conta = await _conta_shopee(db)
    await _pedido(db, integration_id=conta, plataforma="shopee", alerta=NA_FILA)
    assert (await flex_venda.tratar())["pedidos"] == 0
    await db.execute(
        text("UPDATE flex_pedido SET alerta = :a WHERE bling_id = :b"),
        {"a": ALERTA, "b": BLING_ID},
    )
    await db.execute(text("UPDATE bling_orders SET situacao = '9' WHERE bling_id = :b"),
                     {"b": BLING_ID})  # fmt: skip
    await db.commit()
    assert (await flex_venda.tratar())["pedidos"] == 0
    assert threema_falso["enviados"] == []
    assert await _trilha_do_pedido(db) == []


@pytest.mark.asyncio
async def test_threema_fora_tenta_de_novo_sem_desligar_de_novo(
    db, mundo, shopee, threema_falso, monkeypatch
):
    await flex_motor.rodar_motor()
    monkeypatch.setattr(mundo["cfg"], "flex_modo", "ativo")
    monkeypatch.setattr(mundo["cfg"], "flex_shopee_escrita", True)
    await _pedido(db, integration_id=await _conta_shopee(db), plataforma="shopee")
    threema_falso["resposta"]["erro"] = RuntimeError("rede")
    assert (await flex_venda.tratar())["avisados"] == 0
    del threema_falso["resposta"]["erro"]
    assert (await flex_venda.tratar())["avisados"] == 1
    assert len(shopee.escritas) == 1
    assert len(threema_falso["enviados"]) == 2


@pytest.mark.asyncio
async def test_ninguem_para_receber_marca_e_nao_repete(
    db, mundo, shopee, threema_falso, monkeypatch
):
    await flex_motor.rodar_motor()
    await _pedido(db, integration_id=await _conta_shopee(db), plataforma="shopee")

    async def _ninguem(chave, texto, **_kw):
        threema_falso["enviados"].append((chave, texto))
        return {"sent": [], "failed": [], "via": "legado", "motivo": "sem_destinatarios"}

    monkeypatch.setattr(threema_envios, "enviar", _ninguem)
    await flex_venda.tratar()
    await flex_venda.tratar()
    assert len(threema_falso["enviados"]) == 1
    assert ("pedido_sem_sp", "erro", None) in await _trilha_do_pedido(db)


@pytest.mark.asyncio
async def test_worker_chama_depois_do_robo_de_prioridade(monkeypatch):
    chamadas: list[str] = []

    async def _prioridade():
        chamadas.append("prioridade")
        raise RuntimeError("Bling fora")

    async def _tratar():
        chamadas.append("flex_venda")
        return {}

    monkeypatch.setattr(worker, "prioridade_estoque_sweep", _prioridade)
    monkeypatch.setattr(flex_venda, "tratar", _tratar)
    await worker.prioridade_estoque_tick({})
    assert chamadas == ["prioridade", "flex_venda"]


# ---- C: desligar sem espera crescente e sem teto -------------------------------------------


def _estado(status: str | None = "active") -> FlexAnuncioEstado:
    return FlexAnuncioEstado(
        integration_id=uuid.uuid4(),
        external_id="1",
        plataforma="shopee",
        desejado="inelegivel",
        observado="ligado",
        tentativas=3,
        status_anuncio=status,
    )


def test_desligar_falhou_em_anuncio_ativo_espera_pouco_e_pelo_tipo():
    """Anúncio ativo que continua ligado vende pelo Flex: a espera é curta, mas
    não igual para tudo (revisão de 07/12/2026): rede/5xx voltam em 3 min, a
    Shopee "confirmando" em 5/10/20 min, token e limite crescem até 30 min."""
    agora = datetime(2026, 12, 7, 12, tzinfo=UTC)
    rede = ResultadoFlex(flex_api.REPETIR, status_http=500, detalhe="x")
    estranho = ResultadoFlex(flex_api.ERRO, status_http=400, detalhe="x")
    recusa = ResultadoFlex(flex_api.INELEGIVEL, status_http=403, detalhe="item down")

    est = _estado()  # 3 falhas antes; esta é a 4ª
    flex_motor._aplicar_resultado(est, rede, "desligar", agora)
    assert est.tentativas == 4
    assert est.proxima_tentativa == agora + flex_motor._ESPERA_DESLIGAR_ATIVO
    est = _estado(None)  # status desconhecido vale como ativo
    flex_motor._aplicar_resultado(est, rede, "desligar", agora)
    assert est.proxima_tentativa == agora + flex_motor._ESPERA_DESLIGAR_ATIVO

    est = _estado()
    flex_motor._aplicar_resultado(est, estranho, "desligar", agora)
    assert est.proxima_tentativa == agora + timedelta(minutes=30)

    est = _estado()
    flex_motor._aplicar_resultado(est, recusa, "desligar", agora)
    assert est.proxima_tentativa == agora + timedelta(hours=1)

    # Pausado (não vende): a espera crescente de antes.
    est = _estado("paused")
    flex_motor._aplicar_resultado(est, rede, "desligar", agora)
    assert est.proxima_tentativa == agora + flex_motor._espera(4)
    # LIGAR também como antes.
    est = _estado()
    flex_motor._aplicar_resultado(est, rede, "ligar", agora)
    assert est.proxima_tentativa == agora + flex_motor._espera(4)


def test_espera_do_desligar_ativo_por_tipo_de_falha():
    e = flex_motor.espera_desligar_ativo
    minutos = timedelta(minutes=1)
    confirmando = ResultadoFlex(flex_api.REPETIR, detalhe=flex_motor.SHOPEE_CONFIRMANDO)
    # Shopee aceitou e ainda mostra ligado: 5, 10, 20, 20… (menos 1 min de folga:
    # os passes são de 5 em 5 min). Antes era SEM espera — ~20 update_item por
    # anúncio numa noite, sem efeito.
    assert [e(confirmando, n) for n in (1, 2, 3, 4, 9)] == [
        4 * minutos,
        9 * minutos,
        19 * minutos,
        19 * minutos,
        19 * minutos,
    ]
    # Rede / 5xx / 409: 3 min, sempre.
    for st in (None, 409, 500, 503):
        assert e(ResultadoFlex(flex_api.REPETIR, status_http=st, detalhe="x"), 7) == 3 * minutos
    # Limite da conta (429 / "rate limit"), token, erro estranho: crescem (15, 30)
    # e param em 30 min — antes voltavam a cada 3 min, ~36 linhas por anúncio.
    limite = ResultadoFlex(flex_api.REPETIR, status_http=429, detalhe="too many")
    limite_shopee = ResultadoFlex(flex_api.REPETIR, status_http=200, detalhe="error_rate_limit")
    token = ResultadoFlex(flex_api.SEM_PERMISSAO, status_http=401, detalhe="invalid token")
    estranho = ResultadoFlex(flex_api.ERRO, status_http=400, detalhe="x")
    for res in (limite, limite_shopee, token, estranho):
        assert [e(res, n) for n in (1, 2, 3, 12)] == [
            15 * minutos,
            30 * minutos,
            30 * minutos,
            30 * minutos,
        ]


def test_resposta_que_para_as_escritas_da_conta():
    para = flex_motor.para_a_conta
    assert para(ResultadoFlex(flex_api.REPETIR, status_http=429))
    assert para(ResultadoFlex(flex_api.REPETIR, status_http=200, detalhe="error_rate_limit: x"))
    assert para(ResultadoFlex(flex_api.SEM_PERMISSAO, status_http=401))
    assert para(ResultadoFlex(flex_api.SEM_PERMISSAO, detalhe="ml_refresh_failed"))
    # Um anúncio só (403 de outro vendedor, 5xx, recusa, confirmando): segue.
    assert not para(ResultadoFlex(flex_api.SEM_PERMISSAO, status_http=403))
    assert not para(ResultadoFlex(flex_api.REPETIR, status_http=500))
    assert not para(ResultadoFlex(flex_api.INELEGIVEL, status_http=403, detalhe="item down"))
    assert not para(ResultadoFlex(flex_api.REPETIR, detalhe=flex_motor.SHOPEE_CONFIRMANDO))
    assert not para(ResultadoFlex(flex_api.OK, has_flex=False))


@pytest.fixture
def aplicar(monkeypatch):
    """`_aplicar` com a escrita falsa: devolve a ordem das escritas."""
    feitas: list[tuple[str, str]] = []
    # O que a plataforma "responde" a cada anúncio (o padrão é ok).
    respostas: dict[str, ResultadoFlex] = {}

    async def escrever(_cli, *, external_id, acao, ao_chamar=None, **_):
        feitas.append((acao, external_id))
        res = respostas.get(external_id) or ResultadoFlex(flex_api.OK, has_flex=acao == "ligar")
        if ao_chamar is not None:
            ao_chamar(res)
        return res.tipo

    async def nao(_iid):
        return False

    async def montar(_integ):
        return object()

    monkeypatch.setattr(flex_motor, "_escrever", escrever)
    monkeypatch.setattr(flex_motor, "_saiu_de_uso", nao)
    monkeypatch.setattr(flex_motor, "montar_cliente", montar)
    iid = uuid.UUID(int=7)
    iid2 = uuid.UUID(int=8)
    integracoes = {
        iid: Integration(id=iid, platform=IntegrationPlatform.ML, name="x"),
        iid2: Integration(id=iid2, platform=IntegrationPlatform.ML, name="y"),
    }

    async def _rodar(acoes, *, teto=50, prazo=None):
        monkeypatch.setattr(get_settings(), "flex_teto_escritas_por_rodada", teto)
        feitas.clear()
        resumo: dict = {}
        await flex_motor._aplicar(
            acoes, integracoes, {}, modo="ativo", por=None, resumo=resumo, prazo=prazo
        )
        return [ext for _a, ext in feitas], resumo

    _rodar.iid2 = iid2
    _rodar.respostas = respostas
    return iid, _rodar


@pytest.mark.asyncio
async def test_desligar_sem_teto_o_mais_perigoso_primeiro(aplicar):
    iid, rodar = aplicar

    def acao(ext, acao="desligar", **kw):
        return flex_motor._Acao(iid, ext, "ml", acao, True, None, **kw)

    acoes = [
        acao("ligar1", "ligar"),
        acao("ligar2", "ligar"),
        acao("pausado", ativo=False, saldo=0),
        acao("com_peca", saldo=4),
        acao("sem_peca", saldo=0),
        acao("falhou", saldo=0, tentativas=5),
        acao("sem_saldo_lido", saldo=None),
    ]
    ordem, resumo = await rodar(acoes, teto=1)
    assert ordem == ["sem_peca", "sem_saldo_lido", "falhou", "com_peca", "pausado", "ligar1"]
    assert resumo["adiados_teto"] == 1  # o teto é só do ligar
    assert resumo["desligar_ok"] == 5

    # Sem tempo: nada é escrito, tudo fica para a próxima rodada.
    ordem, resumo = await rodar(acoes, prazo=time.monotonic() - 1)
    assert ordem == []
    assert resumo["adiados_prazo"] == 7


@pytest.mark.asyncio
async def test_escritas_param_a_conta_no_limite_ou_token(aplicar, monkeypatch):
    """Revisão de 07/12/2026: como nas leituras, o 1º 429 (ou o token recusado)
    tira a conta do resto da rodada — inclusive dos LIGAR; a outra conta segue."""
    monkeypatch.setattr(flex_motor, "_DESLIGAR_PARALELO", 1)  # ordem estável
    iid, rodar = aplicar
    outra = rodar.iid2

    def acao(ext, conta=iid, acao="desligar"):
        return flex_motor._Acao(conta, ext, "ml", acao, True, None, saldo=0)

    acoes = [acao(f"a{i}") for i in range(4)] + [acao("b1", outra), acao("ligar_a", acao="ligar")]
    rodar.respostas["a1"] = ResultadoFlex(flex_api.REPETIR, status_http=429, detalhe="too many")
    ordem, resumo = await rodar(acoes)
    assert ordem == ["a0", "a1", "b1"]
    assert resumo["contas_paradas_escrita"] == 1
    assert resumo["adiados_limite"] == 3  # a2, a3 e o ligar da conta parada

    rodar.respostas.clear()
    rodar.respostas["a0"] = ResultadoFlex(flex_api.SEM_PERMISSAO, status_http=401)
    ordem, resumo = await rodar(acoes)
    assert ordem == ["a0", "b1"]
    # 403 de um anúncio só (sem "item down") não para a conta.
    rodar.respostas["a0"] = ResultadoFlex(flex_api.SEM_PERMISSAO, status_http=403)
    ordem, _resumo = await rodar(acoes)
    assert ordem == ["a0", "a1", "a2", "a3", "b1", "ligar_a"]


@pytest.mark.asyncio
async def test_desligar_tem_teto_alto_por_conta(aplicar, monkeypatch):
    """Revisão de 07/12/2026: sem teto nenhum, a conta de outra cidade (~8 mil
    anúncios lidos ligados) que passasse a sair do local levaria DELETE em
    todos de uma vez. O teto é por conta (os mais perigosos antes); a outra
    conta não perde a vez."""
    monkeypatch.setattr(flex_motor, "_DESLIGAR_PARALELO", 1)
    monkeypatch.setattr(flex_motor, "_TETO_DESLIGAR_CONTA", 2)
    iid, rodar = aplicar
    acoes = [
        flex_motor._Acao(iid, "com_peca", "ml", "desligar", True, None, saldo=5),
        flex_motor._Acao(iid, "sem_peca1", "ml", "desligar", True, None, saldo=0),
        flex_motor._Acao(iid, "sem_peca2", "ml", "desligar", True, None, saldo=0),
        flex_motor._Acao(rodar.iid2, "outra", "ml", "desligar", True, None, saldo=5),
    ]
    ordem, resumo = await rodar(acoes)
    assert ordem == ["sem_peca1", "sem_peca2", "outra"]
    assert resumo["adiados_teto_desligar"] == 1
    assert flex_motor._TETO_DESLIGAR_CONTA == 2  # o de verdade é alto (500)


def test_teto_de_desligar_por_conta_e_alto():
    assert flex_motor._TETO_DESLIGAR_CONTA >= 500


# ---- D: passe rápido da Shopee ------------------------------------------------------------


def test_passe_rapido_so_le_a_shopee_que_nao_deve_estar_ligada():
    iid = uuid.UUID(int=1)

    def anuncio(ext, plataforma="shopee"):
        return flex_motor.Anuncio(iid, ext, plataforma)

    lista = [anuncio("ml", "ml"), anuncio("quer"), anuncio("nao_quer"), anuncio("inelegivel")]
    decisoes = {
        (iid, "ml"): flex_motor.Decisao("desligado", "x"),
        (iid, "quer"): flex_motor.Decisao("ligado", "x"),
        (iid, "nao_quer"): flex_motor.Decisao("desligado", "x"),
        (iid, "inelegivel"): flex_motor.Decisao("inelegivel", "x"),
    }
    assert [a.external_id for a in flex_motor.da_passada_rapida(lista, decisoes)] == [
        "nao_quer",
        "inelegivel",
    ]


@pytest.mark.asyncio
async def test_passe_rapido_desliga_a_entrega_direta_ligada_por_fora(
    db, mundo, shopee, monkeypatch
):
    # Em observar (ou sem a escrita da Shopee) o passe não roda.
    resumo = await flex_motor.rodar_motor(origem="rapida", rapida=True)
    assert resumo["rodou"] is False and "escrita da Shopee" in resumo["motivo"]
    await flex_motor.rodar_motor()  # a rodada inteira, em observar
    monkeypatch.setattr(mundo["cfg"], "flex_modo", "ativo")
    monkeypatch.setattr(mundo["cfg"], "flex_shopee_escrita", True)
    shopee.chamadas.clear()
    resumo = await flex_motor.rodar_motor(origem="rapida", rapida=True)
    assert resumo["rodou"] is True
    assert [c[0] for c in shopee.chamadas] == ["ler", "ler", "atualizar", "ler"]
    assert (await _estados(db))["777"].observado == "desligado"
    # A Entrega Direta religada por fora: o próximo passe desliga de novo.
    shopee.canais["777"] = [dict(c) for c in shopee.canais["777"]]
    for c in shopee.canais["777"]:
        c["enabled"] = True
    await flex_motor.rodar_motor(origem="rapida", rapida=True)
    assert len(shopee.escritas) == 2


@pytest.mark.asyncio
async def test_passe_rapido_no_worker(monkeypatch):
    pedidos: list[dict] = []

    async def _rodar(**kw):
        pedidos.append(kw)
        return {"ocupado": True}

    async def _carregar(**_kw):
        return None

    monkeypatch.setattr(flex_motor, "rodar_motor", _rodar)
    monkeypatch.setattr(worker.flex_config, "carregar", _carregar)
    monkeypatch.setattr(worker.flex_config, "modo", lambda *a: "ativo")
    await worker.flex_rapida_tick({})
    assert pedidos == [{"origem": "rapida", "rapida": True}]
    # 5 e 10 min depois de cada rodada, nunca no minuto da rodada.
    assert worker._minutos_flex_rapida() & worker._minutos_flex() == set()


# ---- E: descoberta da conta que sai da cidade do local ------------------------------------


@pytest.mark.asyncio
async def test_conta_do_local_e_descoberta_de_30_em_30_min(db, mundo, monkeypatch):
    ml = mundo["ml"]
    await flex_motor.rodar_motor()
    assert ml.descobertas == ["active", "paused"]
    await db.execute(text("UPDATE flex_conta SET descoberta_em = now() - interval '25 minutes'"))
    await db.commit()
    await flex_motor.rodar_motor()
    assert len(ml.descobertas) == 2
    await db.execute(text("UPDATE flex_conta SET descoberta_em = now() - interval '29 minutes'"))
    await db.commit()
    await flex_motor.rodar_motor()
    assert len(ml.descobertas) == 4


@pytest.mark.asyncio
async def test_conta_de_outra_cidade_continua_uma_vez_por_dia(db, mundo, monkeypatch):
    ml = mundo["ml"]
    ml.assinatura = AssinaturaFlex(
        True, "in", "assinatura do Flex ativa",
        origem_cep=ORIGEM_PIRACICABA, origem_cidade="Piracicaba",
    )  # fmt: skip
    await flex_motor.rodar_motor()
    assert ml.descobertas == ["active", "paused"]
    await db.execute(text("UPDATE flex_conta SET descoberta_em = now() - interval '5 hours'"))
    await db.commit()
    await flex_motor.rodar_motor()
    assert len(ml.descobertas) == 2


# ---- Revisão de 07/12/2026 ----------------------------------------------------------------
# 1) o cron do passe rápido nunca sai sem minuto (o arq trava a subida do worker);
# 2) a venda trata cada anúncio: o "ok" de um não encerra o outro;
# 3) freios das escritas (limite/teto por conta — acima) e o passe rápido só escreve na
#    Shopee lida no próprio passe; a "confirmando" espera 5/10/20 min;
# 4) "pendente" no Threema diz que a Shopee AINDA MOSTRA ligado (acima);
# 5) o pedido guarda os anúncios que venderam e o desligar vai neles, sem depender do vínculo;
# 6) a rodada do cron espera a trava do passe rápido; o passe cabe entre as rodadas;
# 7) a espera do desligar ativo depende do tipo de falha (acima).


def test_passe_rapido_nunca_registra_cron_sem_minuto(monkeypatch):
    """FLEX_INTERVALO_MIN=5 (ou 1) deixava o conjunto VAZIO; o arq, com
    `minute=set()`, procura o próximo horário num laço sem fim — na subida do
    worker, que travava inteiro sem erro. Sem minuto livre, sem passe rápido."""
    cfg = get_settings()
    inicio = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)
    for intervalo in range(1, 61):
        monkeypatch.setattr(cfg, "flex_intervalo_min", intervalo)
        crons = worker._crons_flex_rapida()
        if not worker._minutos_flex_rapida():
            assert crons == [], intervalo
            continue
        (c,) = crons
        assert c.minute, intervalo
        assert not set(c.minute) & worker._minutos_flex(), intervalo
        assert next_cron(inicio, minute=c.minute) > inicio  # termina
    for intervalo in (1, 5):
        monkeypatch.setattr(cfg, "flex_intervalo_min", intervalo)
        assert worker._crons_flex_rapida() == []
    # O worker de verdade: nenhum cron com conjunto vazio.
    for c in worker.WorkerSettings.cron_jobs:
        assert not (isinstance(c.minute, set) and not c.minute), c.name


def test_passe_rapido_cabe_entre_as_rodadas():
    """O passe rápido segura a trava do motor: o job dele (leituras e escritas
    com prazo) termina antes da rodada seguinte, 5 min depois — e a rodada
    ainda espera a trava um pouco."""
    assert flex_motor._PRAZO_LEITURAS_RAPIDA_S < flex_motor._PRAZO_ESCRITAS_RAPIDA_S
    assert flex_motor._PRAZO_ESCRITAS_RAPIDA_S + 30 <= worker._FLEX_RAPIDA_TIMEOUT_S
    assert worker._FLEX_RAPIDA_TIMEOUT_S <= 5 * 60 - 60
    # A rodada do cron: a espera conta no prazo dela (900 s de job).
    assert flex_motor._PRAZO_ESCRITAS_S + 60 <= 900
    assert flex_motor.ESPERA_TRAVA_RODADA_S >= 60
    crons = {c.name: c for c in worker.WorkerSettings.cron_jobs}
    rapida = next(c for nome, c in crons.items() if "flex_rapida_tick" in nome)
    assert rapida.timeout_s == worker._FLEX_RAPIDA_TIMEOUT_S


async def _segurar_trava(chave: int, pronto: asyncio.Event, segundos: float) -> None:
    async with flex_motor.session_scope() as s:
        await s.execute(
            text("SELECT pg_advisory_xact_lock(:ns, :k)"), {"ns": SYNC_NAMESPACE, "k": chave}
        )
        pronto.set()
        await asyncio.sleep(segundos)


@pytest.mark.asyncio
async def test_rodada_do_cron_espera_a_trava_em_vez_de_pular(db, mundo):
    """O passe rápido (ou o gancho do pedido) na trava: antes a rodada inteira
    era PULADA — 15 min sem ligar, sem descoberta, sem conferir as contas."""
    pronto = asyncio.Event()
    segura = asyncio.create_task(_segurar_trava(flex_motor._MOTOR_LOCK_KEY, pronto, 1.5))
    await pronto.wait()
    sem_espera = await flex_motor.rodar_motor()
    assert sem_espera.get("ocupado") is True and sem_espera["rodou"] is False
    resumo = await flex_motor.rodar_motor(esperar_trava=10)
    await segura
    assert resumo["rodou"] is True
    assert resumo["esperou_trava_s"] >= 1


@pytest.mark.asyncio
async def test_passe_rapido_nao_escreve_no_ml_nem_pelo_estado_velho(db, mundo, shopee, monkeypatch):
    """O passe rápido é da Shopee: o anúncio do ML lido ligado (estado da
    rodada) não leva DELETE a cada 5 min, e a Shopee que não deu para ler
    agora não é desligada pelo estado antigo."""
    ml = mundo["ml"]
    conta_shopee = await _conta_shopee(db)
    monkeypatch.setattr(mundo["cfg"], "flex_contas", f"{mundo['conta_id']},{conta_shopee}")

    async def _montar(integ):
        return shopee if integ.platform == IntegrationPlatform.SHOPEE else ml

    monkeypatch.setattr(flex_motor, "montar_cliente", _montar)
    await flex_motor.rodar_motor()  # observar: ML e Shopee lidos
    est = await _estados(db)
    assert est["MLB9"].observado == "ligado" and est["MLB9"].desejado != "ligado"
    monkeypatch.setattr(mundo["cfg"], "flex_modo", "ativo")
    monkeypatch.setattr(mundo["cfg"], "flex_shopee_escrita", True)
    ml.chamadas.clear()
    shopee.chamadas.clear()
    # A leitura da Shopee falha neste passe; o estado gravado é velho.
    await db.execute(
        text(
            "UPDATE flex_anuncio_estado SET observado_em = now() - interval '2 hours'"
            " WHERE external_id = '777'"
        )
    )
    await db.commit()
    ler_de_verdade = shopee.ler_canais_flex

    async def _ler_falha(ids, canais):
        shopee.chamadas.append(("ler", list(ids)))
        return {str(i): ResultadoFlex(flex_api.REPETIR, status_http=500) for i in ids}

    monkeypatch.setattr(shopee, "ler_canais_flex", _ler_falha)
    resumo = await flex_motor.rodar_motor(origem="rapida", rapida=True)
    assert resumo["rodou"] is True
    assert ml.chamadas == []  # nem leitura nem DELETE no ML
    assert shopee.chamadas == [("ler", ["777"])]  # só a leitura do passe
    db.expire_all()
    assert (await _estados(db))["777"].leitura_falhas == 1  # a espera da leitura vale
    # Lido ligado no passe: desliga.
    monkeypatch.setattr(shopee, "ler_canais_flex", ler_de_verdade)
    await db.execute(text("UPDATE flex_anuncio_estado SET proxima_leitura = NULL"))
    await db.commit()
    await flex_motor.rodar_motor(origem="rapida", rapida=True)
    assert len(shopee.escritas) == 1
    assert ml.chamadas == []


@pytest.mark.asyncio
async def test_shopee_confirmando_nao_e_reescrita_a_cada_passe(db, mundo, shopee, monkeypatch):
    """A Shopee aceitou e ainda mostra ligado: o passe seguinte relê, mas só
    escreve de novo depois da espera (5, 10, 20 min) — antes eram ~20
    update_item por anúncio numa noite, sem efeito."""
    monkeypatch.setattr(mundo["cfg"], "flex_modo", "ativo")
    monkeypatch.setattr(mundo["cfg"], "flex_shopee_escrita", True)

    async def _aceita_e_nao_mostra(item_id, logistic_info, *, ligar, canais_flex):
        payload = flex_api.payload_canais(logistic_info, canais_flex, ligar)
        shopee.chamadas.append(("atualizar", (str(item_id), payload)))
        return ResultadoFlex(flex_api.OK, has_flex=ligar, status_http=200)

    monkeypatch.setattr(shopee, "atualizar_canal_flex", _aceita_e_nao_mostra)
    await flex_motor.rodar_motor()
    assert len(shopee.escritas) == 1
    resumo = await flex_motor.rodar_motor(origem="rapida", rapida=True)
    assert len(shopee.escritas) == 1  # releu (ainda ligado) e esperou
    assert resumo["esperando_nova_tentativa"] == 1
    # Passou a espera: escreve de novo, e a próxima espera é maior.
    await db.execute(
        text("UPDATE flex_anuncio_estado SET proxima_tentativa = now() - interval '1 second'")
    )
    await db.commit()
    await flex_motor.rodar_motor(origem="rapida", rapida=True)
    assert len(shopee.escritas) == 2
    db.expire_all()
    est = (await _estados(db))["777"]
    assert est.tentativas == 2
    assert timedelta(minutes=8) < est.proxima_tentativa - datetime.now(UTC) <= timedelta(minutes=9)


async def _pedido_ml_tres_anuncios(db, mundo, monkeypatch) -> None:
    """Pedido ML de dg053.ci: MLB1, MLB2 e MLB3 vendem o SKU (vínculo vivo)."""
    await flex_motor.rodar_motor()  # observar: assinatura e origem lidas
    for ext in ("MLB1", "MLB2", "MLB3"):
        mundo["ml"].estado[ext] = True
    monkeypatch.setattr(mundo["cfg"], "flex_modo", "piloto")
    mundo["ml"].chamadas.clear()
    await _pedido(db, integration_id=mundo["conta_id"], plataforma="ml", codigo="dg053.ci")


@pytest.mark.asyncio
async def test_anuncio_ocupado_e_refeito_mesmo_com_outro_ja_desligado(
    db, mundo, threema_falso, monkeypatch
):
    """Dois (aqui três) anúncios vivos do SKU: um estava com a trava presa e
    voltou "ocupado". Antes, o "ok" dos outros dava o pedido por tratado e o
    ocupado NUNCA era tentado de novo; o Threema nem o citava."""
    await _pedido_ml_tres_anuncios(db, mundo, monkeypatch)
    monkeypatch.setattr(flex_motor, "_ESPERA_TRAVA_EMERGENCIA", 0.2)
    pronto = asyncio.Event()
    segura = asyncio.create_task(
        _segurar_trava(flex_motor._chave_trava(mundo["conta_id"], "MLB2"), pronto, 2.0)
    )
    await pronto.wait()
    resumo = await flex_venda.tratar()
    await segura
    assert sorted(e for a, e in mundo["ml"].escritas) == ["MLB1", "MLB3"]
    assert resumo["avisados"] == 1  # o aviso não espera o anúncio ocupado
    ((_chave, texto),) = threema_falso["enviados"]
    assert "Flex do anúncio MLB1 desligado agora" in texto
    assert "ainda está tentando desligar o Flex do anúncio MLB2" in texto

    # A passada seguinte refaz SÓ o MLB2 — e não avisa de novo.
    resumo = await flex_venda.tratar()
    assert sorted(e for a, e in mundo["ml"].escritas) == ["MLB1", "MLB2", "MLB3"]
    assert resumo["desligar"] == 1 and resumo["avisados"] == 0
    assert mundo["ml"].estado["MLB2"] is False
    # Tudo tratado: as passadas seguintes não chamam nada nem gravam trilha.
    trilha = await _trilha_do_pedido(db)
    for _ in range(2):
        resumo = await flex_venda.tratar()
        assert (resumo["desligar"], resumo["avisados"]) == (0, 0)
    assert len(mundo["ml"].escritas) == 3
    assert await _trilha_do_pedido(db) == trilha
    assert len(threema_falso["enviados"]) == 1


@pytest.mark.asyncio
async def test_erro_no_meio_do_desligar_avisa_e_refaz_o_resto(
    db, mundo, threema_falso, monkeypatch
):
    """Erro (de banco, por exemplo) depois do 1º anúncio: o aviso sai mesmo
    assim, e a passada seguinte desliga os anúncios que ficaram sem linha."""
    await _pedido_ml_tres_anuncios(db, mundo, monkeypatch)
    escrever = flex_motor._escrever
    chamadas: list[str] = []

    async def _quebra_no_segundo(cli, **kw):
        chamadas.append(kw["external_id"])
        if len(chamadas) == 2:
            raise RuntimeError("banco caiu")
        return await escrever(cli, **kw)

    monkeypatch.setattr(flex_motor, "_escrever", _quebra_no_segundo)
    resumo = await flex_venda.tratar()
    assert resumo["avisados"] == 1
    assert [e for a, e in mundo["ml"].escritas] == ["MLB1"]
    ((_chave, texto),) = threema_falso["enviados"]
    assert "Flex do anúncio MLB1 desligado agora" in texto
    await flex_venda.tratar()
    assert sorted(e for a, e in mundo["ml"].escritas) == ["MLB1", "MLB2", "MLB3"]
    assert len(threema_falso["enviados"]) == 1


@pytest.mark.asyncio
async def test_desliga_o_anuncio_que_vendeu_mesmo_sem_vinculo(
    db, mundo, threema_falso, monkeypatch
):
    """O anúncio novo sem vínculo (o MLB77, só importado), a variação com
    vínculo morto ou o SKU trocado à mão: o SKU não acha o anúncio, mas o
    pedido diz qual vendeu (`flex_pedido.anuncios`)."""
    await flex_motor.rodar_motor()  # observar: o MLB77 é lido ligado
    monkeypatch.setattr(mundo["cfg"], "flex_modo", "piloto")
    mundo["ml"].chamadas.clear()
    await _pedido(
        db,
        integration_id=mundo["conta_id"],
        plataforma="ml",
        codigo="dg999.pi",  # sem vínculo nenhum
        anuncios=["MLB77"],
    )
    await flex_venda.tratar()
    assert mundo["ml"].escritas == [("desligar", "MLB77")]
    assert mundo["ml"].estado["MLB77"] is False
    assert await _trilha_do_pedido(db) == [
        ("desligar", "ok", "MLB77"),
        ("pedido_sem_sp", "ok", None),
    ]
    ((_chave, texto),) = threema_falso["enviados"]
    assert "Flex do anúncio MLB77 desligado agora" in texto


@pytest.mark.asyncio
async def test_sem_anuncio_no_pedido_vale_o_sku(db, mundo, threema_falso, monkeypatch):
    """O pedido de antes da 0588 (sem os anúncios): como antes, pelo SKU; e o
    anúncio do pedido que também vem pelo SKU não é desligado duas vezes."""
    await flex_motor.rodar_motor()
    monkeypatch.setattr(mundo["cfg"], "flex_modo", "piloto")
    mundo["ml"].chamadas.clear()
    await _pedido(db, integration_id=mundo["conta_id"], plataforma="ml", anuncios=["MLB9"])
    await flex_venda.tratar()
    assert mundo["ml"].escritas == [("desligar", "MLB9")]


def test_anuncios_do_pedido_ml_e_shopee():
    ml = {
        "order_items": [
            {"item": {"id": "MLB5578281811", "variation_id": 1}},
            {"item": {"id": "MLB5578281811", "variation_id": 2}},
            {"item": {"id": "MLB8016647266"}},
            {"item": None},
            "lixo",
        ]
    }
    assert flex_envio.anuncios_do_pedido("ml", ml) == ("MLB5578281811", "MLB8016647266")
    assert flex_envio.anuncios_do_pedido(IntegrationPlatform.ML, {}) == ()
    shopee = {"itens": ["58204977306", "58204977306", 22998480214]}
    assert flex_envio.anuncios_do_pedido("shopee", shopee) == ("58204977306", "22998480214")
    assert flex_envio.anuncios_do_pedido("shopee", None) == ()
    assert flex_envio.anuncios_do_pedido("amazon", ml) == ()


@pytest.mark.asyncio
async def test_shopee_pede_o_item_list_so_quando_o_envio_e_lido():
    cliente = ShopeeClient(
        {"shop_id": 99, "access_token": "tok", "expires_at": int(time.time()) + 3600}
    )
    pedido = {
        "order_sn": "26120798GXWGPP",
        "order_status": "READY_TO_SHIP",
        "package_list": [{"logistics_channel_id": 90022}],
        "shipping_carrier": "Shopee Entrega Direta",
        "item_list": [
            {"item_id": 58204977306, "item_name": "Uranyx C51", "model_id": 1},
            {"item_id": 58204977306, "model_id": 2},
        ],
    }
    corpo = {"error": "", "response": {"order_list": [pedido]}}
    with respx.mock(base_url=cliente._base) as router:
        rota = router.get("/api/v2/order/get_order_detail").mock(
            return_value=httpx.Response(200, json=corpo)
        )
        com = await cliente.get_order_status_map(["26120798GXWGPP"], com_itens=True)
        campos_com = rota.calls.last.request.url.params["response_optional_fields"]
        sem = await cliente.get_order_status_map(["26120798GXWGPP"])
        campos_sem = rota.calls.last.request.url.params["response_optional_fields"]
    assert "item_list" in campos_com.split(",") and "item_list" not in campos_sem.split(",")
    assert com["26120798GXWGPP"]["itens"] == ["58204977306"]  # só o id
    assert "itens" not in sem["26120798GXWGPP"]


@pytest.mark.asyncio
async def test_ml_guarda_os_anuncios_do_pedido_sem_chamada_a_mais():
    marketplace_shipment_check._ml_pack_real_order.clear()
    marketplace_shipment_check._not_found_until.clear()
    chamadas: list[str] = []

    class _ML:
        async def get_order(self, order_id):
            chamadas.append("order")
            return {
                "status": "paid",
                "shipping": {"status": "ready_to_ship", "id": 777},
                "order_items": [{"item": {"id": "MLB5578281811"}}],
            }

        async def get_shipment(self, shipment_id):
            chamadas.append("shipment")
            return {"logistic": {"type": "self_service"}, "status": "ready_to_ship"}

        async def get_shipment_sla(self, shipment_id):
            chamadas.append("sla")
            return {"expected_date": None}

    o = SimpleNamespace(numeroloja="2000016150267101", bling_id=501, marketplace_ship_deadline=None)
    envios: dict[int, dict] = {}
    await marketplace_shipment_check._ml_shipped_for(_ML(), o, {}, envios=envios)
    assert envios[501]["anuncios"] == ("MLB5578281811",)
    assert envios[501]["envio_flex"] is True
    assert chamadas == ["order", "shipment", "sla"]  # as mesmas de antes


@pytest.mark.asyncio
async def test_flex_pedido_guarda_os_anuncios_e_nao_apaga_com_leitura_vazia(db):
    def lido(anuncios=()):
        return flex_envio.EnvioLido(
            bling_id=BLING_ID,
            plataforma="shopee",
            integration_id=None,
            numero=NUMERO,
            numeroloja="26120798GXWGPP",
            envio_tipo="90022",
            envio_flex=True,
            anuncios=anuncios,
        )

    db.add(
        BlingOrder(numero=NUMERO, bling_id=BLING_ID, loja="1", item_index=0,
                   item_codigo="dg1032.pi+a003.pi", situacao="6")
    )  # fmt: skip
    await db.commit()

    async def anuncios_gravados():
        db.expire_all()
        return (
            await db.execute(select(FlexPedido.anuncios).where(FlexPedido.bling_id == BLING_ID))
        ).scalar_one()

    assert await flex_envio.registrar_pedidos_flex(db, [lido(("58204977306",))]) == 1
    await db.commit()
    assert await anuncios_gravados() == ["58204977306"]
    # A leitura que veio sem os anúncios não apaga (e não conta como mudança).
    assert await flex_envio.registrar_pedidos_flex(db, [lido()]) == 0
    await db.commit()
    assert await anuncios_gravados() == ["58204977306"]
