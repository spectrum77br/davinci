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

import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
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
from app.services import flex_local, flex_motor, flex_venda, threema_envios
from app.services.marketplaces import flex_api
from app.services.marketplaces.flex_api import AssinaturaFlex, ResultadoFlex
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
    assert "confere de novo" in t([flex_venda.Desligar("1", "pendente")])
    assert "NÃO deu para desligar" in t([flex_venda.Desligar("1", "erro", erro="500 x")])
    assert "desligue à mão" in t(
        [flex_venda.Desligar("1", "simulado", motivo="... : modo observar: não escreve")]
    )
    assert "nenhum anúncio" in t(
        [flex_venda.Desligar(None, "ignorado", motivo="x: nenhum anúncio vivo da conta")]
    )
    assert "à mão" in t([])


def test_desligar_do_pedido_tenta_de_novo_so_com_erro_em_tudo():
    def linha(resultado):
        return FlexLog(acao="desligar", modo="ativo", resultado=resultado)

    assert flex_venda.ja_desligou([]) is False
    assert flex_venda.ja_desligou([linha("erro")]) is False
    assert flex_venda.ja_desligou([linha("erro"), linha("ok")]) is True
    assert flex_venda.ja_desligou([linha("simulado")]) is True
    assert flex_venda.ja_desligou([linha("erro")] * flex_venda.TENTATIVAS_DESLIGAR) is True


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


def test_desligar_falhou_em_anuncio_ativo_nao_espera_crescendo():
    agora = datetime(2026, 12, 7, 12, tzinfo=UTC)
    confirmando = ResultadoFlex(flex_api.REPETIR, detalhe=flex_motor.SHOPEE_CONFIRMANDO)
    erro = ResultadoFlex(flex_api.ERRO, status_http=500, detalhe="x")
    recusa = ResultadoFlex(flex_api.INELEGIVEL, status_http=403, detalhe="item down")

    est = _estado()
    flex_motor._aplicar_resultado(est, confirmando, "desligar", agora)
    assert (est.tentativas, est.proxima_tentativa) == (4, None)

    est = _estado()
    flex_motor._aplicar_resultado(est, erro, "desligar", agora)
    assert est.proxima_tentativa == agora + flex_motor._ESPERA_DESLIGAR_ATIVO
    est = _estado(None)  # status desconhecido vale como ativo
    flex_motor._aplicar_resultado(est, erro, "desligar", agora)
    assert est.proxima_tentativa == agora + flex_motor._ESPERA_DESLIGAR_ATIVO

    est = _estado()
    flex_motor._aplicar_resultado(est, recusa, "desligar", agora)
    assert est.proxima_tentativa == agora + timedelta(hours=1)

    # Pausado (não vende): a espera crescente de antes.
    est = _estado("paused")
    flex_motor._aplicar_resultado(est, erro, "desligar", agora)
    assert est.proxima_tentativa == agora + flex_motor._espera(4)
    # LIGAR também como antes.
    est = _estado()
    flex_motor._aplicar_resultado(est, erro, "ligar", agora)
    assert est.proxima_tentativa == agora + flex_motor._espera(4)


@pytest.fixture
def aplicar(monkeypatch):
    """`_aplicar` com a escrita falsa: devolve a ordem das escritas."""
    feitas: list[tuple[str, str]] = []

    async def escrever(_cli, *, external_id, acao, **_):
        feitas.append((acao, external_id))
        return "ok"

    async def nao(_iid):
        return False

    async def montar(_integ):
        return object()

    monkeypatch.setattr(flex_motor, "_escrever", escrever)
    monkeypatch.setattr(flex_motor, "_saiu_de_uso", nao)
    monkeypatch.setattr(flex_motor, "montar_cliente", montar)
    iid = uuid.UUID(int=7)
    integ = Integration(id=iid, platform=IntegrationPlatform.ML, name="x")

    async def _rodar(acoes, *, teto=50, prazo=None):
        monkeypatch.setattr(get_settings(), "flex_teto_escritas_por_rodada", teto)
        feitas.clear()
        resumo: dict = {}
        await flex_motor._aplicar(
            acoes, {iid: integ}, {}, modo="ativo", por=None, resumo=resumo, prazo=prazo
        )
        return [ext for _a, ext in feitas], resumo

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
