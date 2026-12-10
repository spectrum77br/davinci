"""M-708 (10/12/2026) — a trava da NF e o Alterar do pedido pelo Estoque de venda (servidor).

A chave é a da M-705 (`services/saldo_lojas_erp`), a mesma da Prioridade e do Flex. Aqui o
Estoque é FALSO: `saldo_lojas_erp.estado` / `ler_saldos` devolvem a leitura do teste e a estrutura
dos kits vem pronta (`routers/nf._estrutura_dos_kits`). O Bling também é falso e registra cada
leitura de saldo: em Ligado ele não pode ser lido.

O que estes testes seguram (o texto da M-708):
- Desligado: a conta de hoje (Bling), sem ler o Estoque;
- Observar: a trava de hoje igual, e o que o Estoque faria só anotado no motivo do painel;
- Ligado: Disponível 0 passa (já desconta a reserva do próprio pedido); Disponível −2 com 3
  pedidos: os 2 mais novos vão para Aguardando Cancelamento; kit pela estrutura do Estoque; o
  83962 segura a peça (sem a janela de 30 dias); código sem registro não trava ninguém; troca de
  código e conferência na mesma volta: o código trocado fica para a volta seguinte; leitura
  incompleta: ninguém vai, ninguém lê o Bling, o pedido espera com o motivo; Amazon pelo botão
  Enfileirar;
- o Alterar do pedido muda junto (a mesma conta).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local.estoque_venda import armazem_do_registro
from app.erp_local.numero import tags_da_lista
from app.models import MargemAudit, NfCommand, NfFaturamento, User
from app.models.pedido_situacao import TIPO_PRODUTO_TROCADO, PedidoAlteracao
from app.routers import nf as nf_router
from app.services import nf_auto_enfileirar, saldo_lojas_erp
from app.services.estoque_fifo import pecas_incertas
from app.services.nf_auto_enfileirar import run_auto_enfileirar_nf
from tests import test_pedido_alteracoes as alt
from tests.test_nf_auto_enfileirar import (
    _FakeRedis,
    _redis_falso,
    _Relogio,
    _seed_loja,
    _sem_espera_do_tipo_de_envio,
    admin,
    limpa_kits,
    relogio,
)
from tests.test_nf_sem_estoque_fifo_regressao import _estado, _fake, _seed_qtd, _usa
from tests.test_pedido_alteracoes import _ambiente, harry

# Fixtures importadas: o pytest acha pelo nome (as autouse valem aqui como nos módulos de origem).
_FIXTURES = (
    admin, limpa_kits, _redis_falso, relogio, _sem_espera_do_tipo_de_envio, _ambiente, harry,
)

TAGS = tags_da_lista(".cd,.ci,.dv,.pi,.ra,.sp")
LIGADO, OBSERVAR, DESLIGADO = (
    saldo_lojas_erp.LIGADO,
    saldo_lojas_erp.OBSERVAR,
    saldo_lojas_erp.DESLIGADO,
)
ESPERA_TROCA = (
    "Estoque de venda: troca de produto ainda não refeita no Estoque ({}) — o pedido espera a"
    " próxima volta"
)


def _leitura(
    saldos: dict[str, int],
    *,
    estado: str = LIGADO,
    completa: bool = True,
    motivo: str | None = None,
    kits: tuple[str, ...] = (),
) -> saldo_lojas_erp.Leitura:
    """Como o ERP manda (M-705): cada código com o número dele (sem a tag) e a soma do número
    (`venda` e `numeros`, sem piso)."""
    numeros: dict[str, int] = {}
    for sku, d in saldos.items():
        n = saldo_lojas_erp.numero_do_codigo(sku, TAGS)
        numeros[n] = numeros.get(n, 0) + d
    codigos = {}
    for sku, d in saldos.items():
        k = sku.lower()
        n = saldo_lojas_erp.numero_do_codigo(k, TAGS)
        codigos[k] = saldo_lojas_erp.CodigoVenda(
            sku=k, numero=n, armazem=armazem_do_registro(k, TAGS), kit=k in kits, ativo=True,
            disponivel=d, venda=numeros[n],
        )
    return saldo_lojas_erp.Leitura(
        estado=estado, chave=estado, completa=completa, motivo=motivo,
        produtos=len(codigos), codigos=codigos, numeros=numeros, tags=TAGS,
    )


class _Estoque:
    """O Estoque falso: a leitura da volta (trocável entre as voltas) e a estrutura dos kits."""

    def __init__(self, leitura, estrutura) -> None:
        self.leitura = leitura
        self.estrutura = estrutura
        self.leituras = 0  # todas (a Prioridade e o Flex também leem, M-706/M-707)
        self.conferencias = 0  # as da trava da NF


def _estoque(monkeypatch, leitura, estrutura=None) -> _Estoque:
    est = _Estoque(leitura, estrutura if estrutura is not None else {})

    async def _posicao() -> str:
        return est.leitura.estado

    async def _ler():
        est.leituras += 1
        return est.leitura

    async def _estrutura(*, fresca: bool = False):
        return est.estrutura

    original = nf_router._leitura_estoque_venda

    async def _da_trava():
        est.conferencias += 1
        return await original()

    monkeypatch.setattr(saldo_lojas_erp, "estado", _posicao)
    monkeypatch.setattr(saldo_lojas_erp, "ler_saldos", _ler)
    monkeypatch.setattr(nf_router, "_estrutura_dos_kits", _estrutura)
    monkeypatch.setattr(nf_router, "_leitura_estoque_venda", _da_trava)
    return est


async def _motivos(db: AsyncSession) -> dict[str, str | None]:
    db.expire_all()
    return {
        f.pedido_bling: f.erro_faturamento
        for f in (await db.execute(select(NfFaturamento))).scalars().all()
    }


def _fora(monkeypatch) -> list[dict]:
    avisos: list[dict] = []

    async def _avisar(_session, fora):
        avisos.append(dict(fora))

    monkeypatch.setattr(nf_auto_enfileirar, "_avisar_negativo_fora_do_lote", _avisar)
    return avisos


# ─────────────── as peças puras ───────────────


def test_estrutura_do_csv_le_o_arquivo_do_erp_e_so_a_do_kit():
    texto = (
        "﻿Código;Descrição;Tipo de estoque;Componente;Quantidade\r\n"
        "K1.CI;Kit;virtual;P1.ci;1\r\n"
        "k1.ci;Kit;virtual;p2.ci;2\r\n"
        "'+x9.ci;Kit esquisito;virtual;'-y1.ci;1,5\r\n"
        "m1.ci;Mala montada;physical;p1.ci;1\r\n"
        "ruim;;virtual;p1.ci;abc\r\n"
    )
    est = nf_router.estrutura_do_csv(texto.encode("utf-8").decode("utf-8-sig"))
    assert est == {
        "k1.ci": [("p1.ci", 1.0), ("p2.ci", 2.0)],
        "+x9.ci": [("-y1.ci", 1.5)],
    }


def test_abrir_kit_abre_kit_dentro_de_kit_e_recusa_ciclo():
    est = {
        "k1.ci": [("p1.ci", 1.0), ("k2.ci", 2.0)],
        "k2.ci": [("p2.ci", 3.0)],
        "c1": [("c2", 1.0)],
        "c2": [("c1", 1.0)],
    }
    assert nf_router.abrir_kit("k1.ci", est) == {"p1.ci": 1.0, "p2.ci": 6.0}
    assert nf_router.abrir_kit("c1", est) is None
    assert nf_router.abrir_kit("p1.ci", est) is None  # não é kit


def test_nota_observar_e_o_texto_do_pedido():
    assert nf_router.nota_observar({"dg056.ci": -1}) == (
        "Observar · pelo Estoque iria para Aguardando Cancelamento (dg056.ci: Disponível −1)"
    )


def test_pecas_incertas_so_quando_a_decisao_pode_mudar():
    saldos = {"b1": -1.0, "b2": 0.0, "b3": 5.0, "b4": -1.0}
    # b1 perdeu a troca e está negativo (pode ser o pedido contado duas vezes); b2 ganhou e o
    # Disponível não cobre a reserva que ainda vem; b3 ganhou e cobre; b4 não teve troca.
    assert pecas_incertas(saldos, {"b2": 1.0, "b3": 1.0}, {"b1": 1.0}) == {"b1", "b2"}
    assert pecas_incertas(saldos, {}, {}) == set()
    assert pecas_incertas({}, {"b9": 1.0}, {"b8": 1.0}) == set()  # sem registro: não sei


@pytest.mark.asyncio
async def test_estrutura_dos_kits_pelo_erp_com_copia(monkeypatch):
    import app.redis_client

    chamadas: list[str] = []
    resposta = {"status": 200}

    def _erp(req: httpx.Request) -> httpx.Response:
        chamadas.append(req.headers.get("X-ERP-Actor", ""))
        assert req.url.path == "/api/erp-local/products-structure.csv"
        corpo = "Código;Descrição;Tipo de estoque;Componente;Quantidade\nk1.ci;K;virtual;p1.ci;2\n"
        return httpx.Response(resposta["status"], content=corpo.encode("utf-8-sig"))

    monkeypatch.setattr(app.redis_client, "redis", _FakeRedis())
    monkeypatch.setattr(nf_router, "_TRANSPORTE_ERP", httpx.MockTransport(_erp))
    assert await nf_router._estrutura_dos_kits() == {"k1.ci": [("p1.ci", 2.0)]}
    assert await nf_router._estrutura_dos_kits() == {"k1.ci": [("p1.ci", 2.0)]}
    assert len(chamadas) == 1  # a segunda veio da cópia
    assert await nf_router._estrutura_dos_kits(fresca=True) == {"k1.ci": [("p1.ci", 2.0)]}
    assert len(chamadas) == 2
    resposta["status"] = 500
    assert await nf_router._estrutura_dos_kits(fresca=True) is None


# ─────────────── a chave ───────────────


@pytest.mark.asyncio
async def test_desligado_a_conta_e_a_de_hoje_e_o_estoque_nem_e_lido(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Desligado: o R1 da regressão, letra por letra (o Bling decide; nenhuma anotação)."""
    est = _estoque(monkeypatch, _leitura({"b1": -5}, estado=DESLIGADO))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555, dias=2)
    await _seed_qtd(db, numero="830002", sku="b1", bling_id=700002, pid=555, dias=1)
    await db.commit()
    fake = _fake(saldos={555: -1.0}, fisicos={555: 1.0})
    _usa(monkeypatch, fake)

    summary = await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700002, 83955)]
    assert fila == ["830001"]
    assert fats == {"830001": "processando", "830002": "sem_estoque"}
    assert await _motivos(db) == {
        "830001": None,
        "830002": "Aguardando Cancelamento — saldo negativo: b1",
    }
    assert est.leituras == 0
    assert "estoque_venda" not in summary


@pytest.mark.asyncio
async def test_chave_sem_redis_vale_desligado(monkeypatch):
    async def _quebra():
        raise RuntimeError("redis de outro laço")

    async def _nunca():
        raise AssertionError("Desligado não lê o Estoque")

    monkeypatch.setattr(saldo_lojas_erp, "estado", _quebra)
    monkeypatch.setattr(saldo_lojas_erp, "ler_saldos", _nunca)
    assert await nf_router._leitura_estoque_venda() is None


# ─────────────── Observar ───────────────


@pytest.mark.asyncio
async def test_observar_a_trava_de_hoje_segue_e_o_estoque_so_anota(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """O Bling manda o 830002 (b1) para 83955 e deixa o 830003 (c1). O Estoque diria o contrário
    (b1 com 0, c1 com −1): nada muda no pedido, só a anotação no motivo do painel."""
    est = _estoque(monkeypatch, _leitura({"b1": 0, "c1": -1}, estado=OBSERVAR))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555, dias=3)
    await _seed_qtd(db, numero="830002", sku="b1", bling_id=700002, pid=555, dias=2)
    await _seed_qtd(db, numero="830003", sku="c1", bling_id=700003, pid=556, dias=1)
    await db.commit()
    fake = _fake(saldos={555: -1.0, 556: 5.0}, fisicos={555: 1.0, 556: 5.0})
    _usa(monkeypatch, fake)

    summary = await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    # A trava de hoje, igual ao Desligado.
    assert fake.chamadas == [(700002, 83955)]
    assert fila == ["830001", "830003"]
    assert fats == {"830001": "processando", "830002": "sem_estoque", "830003": "processando"}
    assert fake.pedidos_saldos  # o Bling foi lido, como hoje
    # E a anotação do que o Estoque faria.
    assert await _motivos(db) == {
        "830001": None,
        "830002": "Aguardando Cancelamento — saldo negativo: b1",
        "830003": (
            "Observar · pelo Estoque iria para Aguardando Cancelamento (c1: Disponível −1)"
        ),
    }
    assert est.conferencias == 1  # uma leitura por volta na trava, depois da Prioridade
    assert summary["estoque_venda"] == OBSERVAR
    assert summary["observar_83955"] == 1


@pytest.mark.asyncio
async def test_observar_anota_na_frente_do_motivo_de_hoje_e_troca_a_anotacao(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Os dois mandam o 830002: a anotação vai À FRENTE do motivo de hoje (quem lê os códigos
    depois de "saldo negativo:" continua achando) e a seguinte troca a anterior."""
    _estoque(monkeypatch, _leitura({"b1": -1}, estado=OBSERVAR))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555, dias=2)
    await _seed_qtd(db, numero="830002", sku="b1", bling_id=700002, pid=555, dias=1)
    await db.commit()
    _usa(monkeypatch, _fake(saldos={555: -1.0}, fisicos={555: 1.0}))

    await run_auto_enfileirar_nf()
    nota = "Observar · pelo Estoque iria para Aguardando Cancelamento (b1: Disponível −1)"
    hoje = "Aguardando Cancelamento — saldo negativo: b1"
    assert (await _motivos(db))["830002"] == f"{nota} | {hoje}"
    from app.services.atendimento.ag_cancelamento import skus_do_erro

    assert skus_do_erro(f"{nota} | {hoje}") == ("b1",)
    await nf_router._anotar_estoque_venda(db, {"830002": nota.replace("−1", "−2")})
    await db.commit()
    assert (await _motivos(db))["830002"] == f"{nota.replace('−1', '−2')} | {hoje}"


@pytest.mark.asyncio
async def test_observar_com_leitura_incompleta_nao_anota_nada(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    _estoque(monkeypatch, _leitura({}, estado=OBSERVAR, completa=False, motivo="sem resposta"))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555)
    await db.commit()
    _usa(monkeypatch, _fake(saldos={555: 3.0}))

    await run_auto_enfileirar_nf()
    fila, _fats = await _estado(db)
    assert fila == ["830001"]
    assert await _motivos(db) == {"830001": None}


# ─────────────── Ligado ───────────────


@pytest.mark.asyncio
async def test_ligado_disponivel_zero_com_a_reserva_do_proprio_pedido_passa(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """O Bling diria −1 (sairia para 83955); o Estoque, 0: o Disponível já desconta a reserva do
    próprio pedido — passa, e o Bling nem é lido."""
    est = _estoque(monkeypatch, _leitura({"b1": 0}))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555)
    await db.commit()
    fake = _fake(saldos={555: -1.0}, fisicos={555: 0.0})
    _usa(monkeypatch, fake)

    summary = await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fila == ["830001"]
    assert fats == {"830001": "processando"}
    assert fake.chamadas == [] and fake.pedidos_saldos == []
    assert est.conferencias == 1
    assert summary["estoque_venda"] == LIGADO


@pytest.mark.parametrize(
    ("qtds", "vao"),
    [((1, 1, 1), ["830002", "830003"]), ((1, 1, 2), ["830003"])],
)
@pytest.mark.asyncio
async def test_ligado_disponivel_menos_2_com_3_pedidos_vao_os_mais_novos(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, qtds, vao
):
    """Disponível −2: os pedidos mais novos do código que somam 2 unidades vão para Aguardando
    Cancelamento (com o recado nas Observações, a marca e o motivo de sempre)."""
    _estoque(monkeypatch, _leitura({"b1": -2}))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    for i, q in enumerate(qtds, start=1):
        await _seed_qtd(
            db, numero=f"83000{i}", sku="b1", bling_id=700000 + i, pid=555, qtd=q, dias=5 - i
        )
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert sorted(fake.chamadas) == [(700000 + int(n[-1]), 83955) for n in vao]
    assert fila == [n for n in ("830001", "830002", "830003") if n not in vao]
    assert {n for n, s in fats.items() if s == "sem_estoque"} == set(vao)
    motivos = await _motivos(db)
    assert all(motivos[n] == "Aguardando Cancelamento — saldo negativo: b1" for n in vao)
    assert {b for b, _corpo in fake.puts} == {700000 + int(n[-1]) for n in vao}
    assert all("Sem estoque — saldo negativo: b1" in c["observacoes"] for _b, c in fake.puts)
    assert fake.pedidos_saldos == []


@pytest.mark.asyncio
async def test_ligado_kit_pela_estrutura_do_estoque(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """k1.ci = p1.ci + 2 × p2.ci. p2.ci com Disponível −2: o kit (mais novo) leva as 2 que
    faltam e vai; o simples mais antigo passa. O motivo traz o código do pedido (o kit)."""
    _estoque(
        monkeypatch,
        _leitura({"p1.ci": 3, "p2.ci": -2, "k1.ci": -1}, kits=("k1.ci",)),
        {"k1.ci": [("p1.ci", 1.0), ("p2.ci", 2.0)]},
    )
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="p2.ci", bling_id=700001, pid=561, dias=2)
    await _seed_qtd(db, numero="830002", sku="k1.ci", bling_id=700002, pid=901, dias=1)
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700002, 83955)]
    assert fila == ["830001"]
    assert fats == {"830001": "processando", "830002": "sem_estoque"}
    assert (await _motivos(db))["830002"] == "Aguardando Cancelamento — saldo negativo: k1.ci"


@pytest.mark.asyncio
async def test_ligado_kit_sem_estrutura_lida_ninguem_vai(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """A estrutura dos kits não deu para ler: o kit espera, e quem leva a peça curta também (não
    dá para saber quem a segura pelo kit). Ninguém vai para 83955."""
    est = _estoque(
        monkeypatch, _leitura({"p2.ci": -1, "k1.ci": -1}, kits=("k1.ci",)), {"x": [("y", 1.0)]}
    )
    est.estrutura = None
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="p2.ci", bling_id=700001, pid=561, dias=2)
    await _seed_qtd(db, numero="830002", sku="k1.ci", bling_id=700002, pid=901, dias=1)
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [] and fila == [] and fake.pedidos_saldos == []
    assert fats == {"830001": None, "830002": None}
    motivos = await _motivos(db)
    assert motivos["830002"] == (
        "Estoque de venda: estrutura do kit não lida (k1.ci) — o pedido espera a próxima volta"
    )
    assert motivos["830001"] == (
        "Estoque de venda: estrutura dos kits não lida (p2.ci) — o pedido espera a próxima volta"
    )


@pytest.mark.asyncio
async def test_ligado_83962_segura_a_peca_sem_a_janela_de_30_dias(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """O 830001 em Verificar Cancelamento (83962), de 45 dias atrás, segura a peça (o Estoque o
    reserva): o 830002 em aberto, mais novo, é quem fica sem. O 83962 não é mexido."""
    _estoque(monkeypatch, _leitura({"b1": -1}))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(
        db, numero="830001", sku="b1", bling_id=700001, pid=555, dias=45, situacao="83962"
    )
    await _seed_qtd(db, numero="830002", sku="b1", bling_id=700002, pid=555, dias=1)
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700002, 83955)]
    assert fila == []
    assert fats == {"830002": "sem_estoque"}


@pytest.mark.asyncio
async def test_ligado_83962_mais_novo_fica_com_a_falta_e_so_avisa(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    _estoque(monkeypatch, _leitura({"b1": -1}))
    avisos = _fora(monkeypatch)
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555, dias=2)
    await _seed_qtd(
        db, numero="830002", sku="b1", bling_id=700002, pid=555, dias=1, situacao="83962"
    )
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, _fats = await _estado(db)
    assert fake.chamadas == []
    assert fila == ["830001"]
    assert avisos == [{"830002": ["b1"]}]


@pytest.mark.asyncio
async def test_ligado_codigo_sem_registro_no_estoque_nao_trava_ninguem(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """zz9 não está no Estoque ("não sei"): ninguém vai para 83955 por ele, e o Bling não é lido
    para descobrir. O b1 do mesmo pedido, negativo, decide normalmente."""
    _estoque(monkeypatch, _leitura({"b1": -1}))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="zz9", bling_id=700001, pid=599, dias=2)
    await _seed_qtd(db, numero="830002", sku="b1", bling_id=700002, pid=555, dias=1)
    await db.commit()
    fake = _fake(saldos={599: -3.0})
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700002, 83955)]
    assert fila == ["830001"]
    assert fats == {"830001": "processando", "830002": "sem_estoque"}
    assert fake.pedidos_saldos == []


@pytest.mark.asyncio
async def test_ligado_troca_e_conferencia_na_mesma_volta_fica_para_a_seguinte(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, relogio: _Relogio
):
    """A Prioridade acabou de trocar o 830002 de b1 para b2 (trilha da Margem). O Estoque ainda não
    refez a reserva: b1 −1 (o 830002 contado no antigo), b2 0 (ainda sem ele). Ninguém vai para
    83955 agora; os dois códigos ficam para a volta seguinte. Refeita (fora da janela), b2 −1: o
    830002 vai, o 830001 passa."""
    est = _estoque(monkeypatch, _leitura({"b1": -1, "b2": 0}))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555, dias=2)
    await _seed_qtd(db, numero="830002", sku="b2", bling_id=700002, pid=556, dias=1)
    db.add(
        MargemAudit(
            pedido_bling="830002", bling_id="700002", sku="b2", acao="sku",
            valor_antigo="b1", valor_novo="b2", origem="prioridade_estoque",
        )
    )
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [] and fila == [] and fake.pedidos_saldos == []
    assert fats == {"830001": None, "830002": None}
    assert await _motivos(db) == {
        "830001": ESPERA_TROCA.format("b1"),
        "830002": ESPERA_TROCA.format("b2"),
    }

    # A volta seguinte, fora da janela da troca, com a reserva refeita.
    await db.execute(
        update(MargemAudit).values(created_at=datetime.now(UTC) - timedelta(minutes=11))
    )
    await db.commit()
    est.leitura = _leitura({"b1": 0, "b2": -1})
    relogio.avanca(6)
    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700002, 83955)]
    assert fila == ["830001"]
    assert fats == {"830001": "processando", "830002": "sem_estoque"}
    assert await _motivos(db) == {
        "830001": None,
        "830002": "Aguardando Cancelamento — saldo negativo: b2",
    }


@pytest.mark.asyncio
async def test_ligado_troca_com_folga_no_codigo_novo_nao_espera(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """A janela só segura quando a decisão pode mudar: b2 com 5 cobre a reserva que ainda vem."""
    _estoque(monkeypatch, _leitura({"b1": 3, "b2": 5}))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830002", sku="b2", bling_id=700002, pid=556)
    db.add(
        MargemAudit(
            pedido_bling="830002", bling_id="700002", sku="b2", acao="sku",
            valor_antigo="b1", valor_novo="b2", origem="prioridade_estoque",
        )
    )
    await db.commit()
    _usa(monkeypatch, _fake())
    await run_auto_enfileirar_nf()
    fila, _fats = await _estado(db)
    assert fila == ["830002"]


# ─────────────── regra nova (10/12): a conta é pelo NÚMERO (produto sem tag) ───────────────


@pytest.mark.asyncio
async def test_ligado_item_sem_tag_conta_pelo_numero_com_os_que_tem_tag(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """dg054 (sem tag) e dg054.sp são o mesmo número: dg054.ci −2 + dg054.sp 1 = −1. O mais novo
    do número (o 830002, com o código sem tag) vai; o item sem tag não vira "não sei"."""
    _estoque(monkeypatch, _leitura({"dg054.ci": -2, "dg054.sp": 1}))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="dg054.sp", bling_id=700001, pid=561, dias=2)
    await _seed_qtd(db, numero="830002", sku="dg054", bling_id=700002, pid=562, dias=1)
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700002, 83955)]
    assert fila == ["830001"]
    assert fats == {"830001": "processando", "830002": "sem_estoque"}
    assert (await _motivos(db))["830002"] == "Aguardando Cancelamento — saldo negativo: dg054"
    assert fake.pedidos_saldos == []


@pytest.mark.asyncio
async def test_ligado_codigo_com_tag_negativo_e_numero_com_saldo_passa(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """dg054.ci −3 sozinho faltaria; o número (−3 + 5 = 2) tem: ninguém vai."""
    _estoque(monkeypatch, _leitura({"dg054.ci": -3, "dg054.sp": 5}))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="dg054.ci", bling_id=700001, pid=561, dias=1)
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [] and fila == ["830001"]
    assert fats == {"830001": "processando"}


@pytest.mark.asyncio
async def test_ligado_kit_sem_tag_pela_estrutura_de_um_registro_do_numero(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """O kit dg053+a001 (sem tag) não tem estrutura própria no Estoque: vale a de
    dg053.ci+a001.ci, peça a peça no número. a001 (.ci −1 + .sp 0) = −1: o kit, mais novo,
    vai; o a001.sp mais antigo passa."""
    _estoque(
        monkeypatch,
        _leitura(
            {"dg053.ci": 1, "a001.ci": -1, "a001.sp": 0, "dg053.ci+a001.ci": 0},
            kits=("dg053.ci+a001.ci",),
        ),
        {"dg053.ci+a001.ci": [("dg053.ci", 1.0), ("a001.ci", 1.0)]},
    )
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="a001.sp", bling_id=700001, pid=561, dias=2)
    await _seed_qtd(db, numero="830002", sku="dg053+a001", bling_id=700002, pid=901, dias=1)
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700002, 83955)]
    assert fila == ["830001"]
    assert (await _motivos(db))["830002"] == (
        "Aguardando Cancelamento — saldo negativo: dg053+a001"
    )


@pytest.mark.asyncio
async def test_ligado_troca_de_tag_no_mesmo_numero_nao_espera(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """A Prioridade de hoje trocou o 830002 de dg054.ci para dg054.sp agora: pelo número a soma é a
    mesma, a troca se anula e ninguém espera. dg054 = −1: o mais novo vai na hora."""
    _estoque(monkeypatch, _leitura({"dg054.ci": -1, "dg054.sp": 0}))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="dg054.ci", bling_id=700001, pid=561, dias=2)
    await _seed_qtd(db, numero="830002", sku="dg054.sp", bling_id=700002, pid=562, dias=1)
    db.add(
        MargemAudit(
            pedido_bling="830002", bling_id="700002", sku="dg054.sp", acao="sku",
            valor_antigo="dg054.ci", valor_novo="dg054.sp", origem="prioridade_estoque",
        )
    )
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700002, 83955)]
    assert fila == ["830001"]
    assert (await _motivos(db))["830002"] == "Aguardando Cancelamento — saldo negativo: dg054.sp"


@pytest.mark.asyncio
async def test_trocas_recentes_junta_a_margem_e_as_alteracoes(db: AsyncSession):
    """A mesma troca nas duas trilhas (o Alterar grava as duas) conta uma vez, com a quantidade
    do Alterar; a troca velha não conta."""
    db.add_all([
        MargemAudit(
            pedido_bling="830002", acao="sku", valor_antigo="B1", valor_novo="b2",
            origem="pedido_alteracao",
        ),
        MargemAudit(
            pedido_bling="830003", acao="sku", valor_antigo="c1", valor_novo="c2",
            origem="prioridade_estoque",
            created_at=datetime.now(UTC) - timedelta(minutes=30),
        ),
        MargemAudit(
            pedido_bling="830004", acao="preco", valor_antigo="1", valor_novo="2",
            origem="margem",
        ),
        PedidoAlteracao(
            numero="830002", usuario_nome="harry potter", tipo=TIPO_PRODUTO_TROCADO,
            texto="Produto trocado", sku_antes="b1", sku_depois="b2", dados={"quantidade": 2},
        ),
    ])
    await db.commit()
    assert await nf_router._trocas_recentes(db) == {("830002", "b1", "b2"): 2.0}


@pytest.mark.asyncio
async def test_ligado_leitura_incompleta_ninguem_vai_e_o_pedido_espera(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, relogio: _Relogio
):
    """Leitura incompleta: ninguém vai para 83955, o Bling não é lido, nenhum comando; o pedido
    fica sem marca, com o motivo no painel, e entra sozinho na volta seguinte."""
    est = _estoque(monkeypatch, _leitura({"b1": -1}, completa=False, motivo="menos produtos"))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555, dias=2)
    await _seed_qtd(db, numero="830002", sku="b1", bling_id=700002, pid=555, dias=1)
    await db.commit()
    fake = _fake(saldos={555: -1.0})
    _usa(monkeypatch, fake)

    summary = await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [] and fila == [] and fake.pedidos_saldos == []
    assert fats == {"830001": None, "830002": None}
    espera = (
        "Estoque de venda: leitura incompleta (menos produtos) — o pedido espera a próxima volta"
    )
    assert await _motivos(db) == {"830001": espera, "830002": espera}
    assert summary["adiados_estoque"] == 2
    assert "sem_leitura_longa" not in summary

    est.leitura = _leitura({"b1": 1})
    relogio.avanca(6)
    await run_auto_enfileirar_nf()
    fila, _fats = await _estado(db)
    assert fila == ["830001", "830002"]
    assert await _motivos(db) == {"830001": None, "830002": None}


@pytest.mark.asyncio
async def test_ligado_erro_na_conta_vale_como_leitura_incompleta(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    _estoque(monkeypatch, _leitura({"b1": -1}))

    async def _quebra(_session):
        raise RuntimeError("tabela sumiu")

    monkeypatch.setattr(nf_router, "_trocas_recentes", _quebra)
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555)
    await db.commit()
    fake = _fake(saldos={555: -1.0})
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, _fats = await _estado(db)
    assert fake.chamadas == [] and fila == [] and fake.pedidos_saldos == []
    assert (await _motivos(db))["830001"] == (
        "Estoque de venda: leitura incompleta (erro na conferência) — o pedido espera a"
        " próxima volta"
    )


# ─────────────── o botão Enfileirar (Amazon) ───────────────


@pytest.mark.asyncio
async def test_ligado_amazon_pelo_enfileirar(
    db: AsyncSession, client, admin: User, auth_as, monkeypatch: pytest.MonkeyPatch
):
    """A Amazon só passa pela conferência no botão Enfileirar: em Ligado, a do Estoque."""
    auth_as(admin)
    _estoque(monkeypatch, _leitura({"b1": -1}))
    await _seed_loja(db, admin, plataforma="amazon", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555, dias=2)
    await _seed_qtd(db, numero="830002", sku="b1", bling_id=700002, pid=555, dias=1)
    await db.commit()
    fake = _fake(saldos={555: 5.0})
    _usa(monkeypatch, fake)

    r = await client.post(
        "/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["830001", "830002"]}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pedidos_ok"] == 1
    assert body["pulados"] == [
        {"numero": "830002", "motivo": "sem estoque (b1) — Aguardando Cancelamento"}
    ]
    assert body["avisos"] == []
    assert fake.chamadas == [(700002, 83955)]
    assert fake.pedidos_saldos == []
    fila, fats = await _estado(db)
    assert fila == ["830001"]
    assert fats == {"830001": "processando", "830002": "sem_estoque"}


@pytest.mark.asyncio
async def test_ligado_enfileirar_com_leitura_incompleta_422_com_o_motivo(
    db: AsyncSession, client, admin: User, auth_as, monkeypatch: pytest.MonkeyPatch
):
    auth_as(admin)
    _estoque(monkeypatch, _leitura({}, completa=False, motivo="sem resposta"))
    await _seed_loja(db, admin, plataforma="amazon", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555)
    await db.commit()
    fake = _fake(saldos={555: 5.0})
    _usa(monkeypatch, fake)

    r = await client.post("/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["830001"]})
    assert r.status_code == 422, r.text
    espera = "Estoque de venda: leitura incompleta (sem resposta) — o pedido espera a próxima volta"
    assert r.json()["detail"]["pulados"] == [{"numero": "830001", "motivo": espera}]
    assert fake.chamadas == [] and fake.pedidos_saldos == []
    assert await _motivos(db) == {"830001": espera}
    assert (await db.execute(select(NfCommand))).scalars().all() == []


@pytest.mark.asyncio
async def test_observar_enfileirar_avisa_o_que_o_estoque_faria(
    db: AsyncSession, client, admin: User, auth_as, monkeypatch: pytest.MonkeyPatch
):
    auth_as(admin)
    _estoque(monkeypatch, _leitura({"b1": -1}, estado=OBSERVAR))
    await _seed_loja(db, admin, plataforma="amazon", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555)
    await db.commit()
    fake = _fake(saldos={555: 0.0})
    _usa(monkeypatch, fake)

    r = await client.post("/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["830001"]})
    assert r.status_code == 200, r.text
    nota = "Observar · pelo Estoque iria para Aguardando Cancelamento (b1: Disponível −1)"
    assert r.json()["pulados"] == []
    assert r.json()["avisos"] == [{"numero": "830001", "motivo": nota}]
    assert fake.chamadas == []
    assert await _motivos(db) == {"830001": nota}


# ─────────────── o Alterar do pedido (M-190) muda junto ───────────────


def _estoque_alterar(monkeypatch, saldos: dict[str, int], **kw) -> _Estoque:
    return _estoque(monkeypatch, _leitura(saldos, **kw))


async def test_alterar_ligado_le_o_estoque_e_nao_o_bling(client, db, harry, monkeypatch):
    """O Rosa com Disponível −1 (só o 310854 o segura): falta para ele; o Azul com 4: a troca
    grava. O Bling diria outra coisa (Rosa 3, Azul 0) e nem é lido para o saldo."""
    bling = await alt._cenario(db, monkeypatch, harry)
    bling.saldos.update({alt.PID[alt.ROSA]: 3, alt.PID[alt.AZUL_CLARO]: 0})
    _estoque_alterar(monkeypatch, {alt.ROSA: -1, alt.SINAL: 4, alt.AZUL_CLARO: 4})
    g = (await client.get(f"{alt.URL}/alteracoes")).json()
    assert g["estoque"] == {
        alt.SINAL: {"disponivel": 4, "falta": False},
        alt.ROSA: {"disponivel": -1, "falta": True},
    }
    r = await alt._trocar(client)
    assert r.status_code == 201, r.text
    assert "SALDOS" not in [c[0] for c in bling.chamadas]


async def test_alterar_ligado_o_novo_pelo_disponivel_do_estoque(client, db, harry, monkeypatch):
    bling = await alt._cenario(db, monkeypatch, harry)  # o Bling: Azul com 4
    _estoque_alterar(monkeypatch, {alt.ROSA: -1, alt.SINAL: 4, alt.AZUL_CLARO: 0})
    r = await alt._trocar(client)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "sem_estoque"
    assert bling.puts() == []


async def test_alterar_ligado_83962_conta_a_reserva(client, db, harry, monkeypatch):
    """Em Ligado o 83962 é reservado pelo Estoque: Disponível 0 já tem a peça dele (no Desligado,
    0 em 83962 falta — test_m190_aguardando_e_verificar...)."""
    await alt._cenario(db, monkeypatch, harry, situacao="83962", bling_situacao=83962)
    _estoque_alterar(monkeypatch, {alt.ROSA: 0, alt.SINAL: 4, alt.AZUL_CLARO: 4})
    g = (await client.get(f"{alt.URL}/alteracoes")).json()
    assert g["estoque"][alt.ROSA] == {"disponivel": 0, "falta": False}
    r = await alt._trocar(client)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "ja_tem_estoque"


async def test_alterar_ligado_leitura_incompleta_nao_mostra_e_nao_troca(
    client, db, harry, monkeypatch
):
    bling = await alt._cenario(db, monkeypatch, harry)
    _estoque_alterar(monkeypatch, {}, completa=False, motivo="sem resposta")
    g = (await client.get(f"{alt.URL}/alteracoes")).json()
    assert g["estoque"] == {
        alt.SINAL: {"disponivel": None, "falta": None},
        alt.ROSA: {"disponivel": None, "falta": None},
    }
    r = await alt._trocar(client)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "indisponivel"
    assert bling.puts() == []
    assert "SALDOS" not in [c[0] for c in bling.chamadas]


async def test_alterar_observar_e_o_de_hoje(client, db, harry, monkeypatch):
    """Observar: o Alterar segue o Bling (o mesmo do test_m190_get_traz_o_estoque...)."""
    bling = await alt._cenario(db, monkeypatch, harry)
    _estoque_alterar(monkeypatch, {alt.ROSA: 5, alt.SINAL: 5}, estado=OBSERVAR)
    g = (await client.get(f"{alt.URL}/alteracoes")).json()
    assert g["estoque"] == {
        alt.SINAL: {"disponivel": 4, "falta": False},
        alt.ROSA: {"disponivel": -1, "falta": True},
    }
    assert "SALDOS" in [c[0] for c in bling.chamadas]


async def test_alterar_ligado_pelo_numero_soma_o_codigo_com_tag(client, db, harry, monkeypatch):
    """Regra nova (10/12): o Rosa (sem tag) com −1 e o mesmo número no .sp com 3: o número tem 2,
    não falta. O GET mostra o Disponível do número."""
    await alt._cenario(db, monkeypatch, harry)
    _estoque_alterar(monkeypatch, {alt.ROSA: -1, f"{alt.ROSA}.sp": 3, alt.SINAL: 4})
    g = (await client.get(f"{alt.URL}/alteracoes")).json()
    assert g["estoque"][alt.ROSA] == {"disponivel": 2, "falta": False}


async def test_alterar_ligado_o_novo_sem_tag_acha_o_numero(client, db, harry, monkeypatch):
    """O Azul claro só existe no Estoque como .ci (4): a troca para o código sem tag grava."""
    await alt._cenario(db, monkeypatch, harry)
    _estoque_alterar(
        monkeypatch, {alt.ROSA: -1, f"{alt.ROSA}.sp": 0, alt.SINAL: 4, f"{alt.AZUL_CLARO}.ci": 4}
    )
    r = await alt._trocar(client)
    assert r.status_code == 201, r.text
