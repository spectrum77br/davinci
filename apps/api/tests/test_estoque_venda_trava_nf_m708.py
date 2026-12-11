"""M-708 (10/12/2026) — a trava da NF e o Alterar do pedido pelo Estoque de venda (servidor).

A chave é a da M-705 (`services/saldo_lojas_erp`), a mesma da Prioridade e do Flex. Aqui o
Estoque é FALSO: `saldo_lojas_erp.estado` / `ler_saldos` devolvem a leitura do teste e o livro da
reserva vem pronto (`routers/nf._reserva_do_estoque`). O Bling também é falso e registra cada
leitura de saldo: em Ligado ele não pode ser lido.

O que estes testes seguram (o texto da M-708):
- Desligado: a conta de hoje (Bling), sem ler o Estoque;
- Observar: a trava de hoje igual, e o que o Estoque faria só anotado no motivo do painel;
- Ligado (decisão do dono, 10/12 13:40): pela RESERVA do Estoque (o livro de
  erp_local/reserva_conferencia, falso aqui como a leitura). O pedido que o Estoque ainda não
  reservou espera; o que ele tentou e não achou a peça fica segurado; o item sem produto no Bling
  cai na mesma regra. O reservado confere pela reserva: Disponível 0 passa (já desconta o próprio
  pedido); Disponível −2 com 3 donos: os 2 mais novos vão para Aguardando Cancelamento; kit pelas
  peças que a reserva segura; o 83962 segura a peça; reservado no armazém vazio com o número em
  outro: espera. Troca de código ainda não refeita na reserva: espera. Reserva fora de Ligada,
  ERP sem resposta, leitura incompleta: ninguém vai, ninguém lê o Bling, o pedido espera com o
  motivo; Amazon pelo botão Enfileirar;
- o Alterar do pedido muda junto (a mesma conta).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local.estoque_venda import armazem_do_registro
from app.erp_local.numero import tags_da_lista
from app.erp_local.reserva_pedidos import _chave_item
from app.models import MargemAudit, NfCommand, NfFaturamento, User
from app.models.flex import FlexPedido
from app.models.pedido_situacao import TIPO_PRODUTO_TROCADO, PedidoAlteracao
from app.routers import nf as nf_router
from app.services import nf_auto_enfileirar, saldo_lojas_erp
from app.services.estoque_fifo import pecas_incertas
from app.services.nf_auto_enfileirar import run_auto_enfileirar_nf
from tests import test_pedido_alteracoes as alt
from tests.test_nf_auto_enfileirar import (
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
LIGADO_RESERVA = "ligada"  # a posição da reserva pelos pedidos (reserva_pedidos_meta)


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
    """O Estoque falso: a leitura da volta e o livro da reserva pelos pedidos (trocáveis entre as
    voltas). `livro` None = o ERP não respondeu à pergunta da reserva."""

    def __init__(self, leitura, livro) -> None:
        self.leitura = leitura
        self.livro = livro
        self.leituras = 0  # todas (a Prioridade e o Flex também leem, M-706/M-707)
        self.conferencias = 0  # as da trava da NF
        self.reservas: list[list[int]] = []  # as perguntas ao livro da reserva


def _livro(
    pedidos: dict[int, tuple[str, list[tuple[str, int]]]] | None = None,
    disponivel: dict[str, int] | None = None,
    *,
    kits: dict[str, dict[str, int]] | None = None,
    codigos: dict[str, str] | None = None,
    sem_peca: dict[str, str] | None = None,
    estados: dict[int, str] | None = None,
    pendentes: dict[int, str] | None = None,
    reserva: str = LIGADO_RESERVA,
) -> dict:
    """O livro como o ERP o guarda (erp_local/reserva_conferencia): `pedidos` = {bling_id:
    (numero, [(código, unidades)])}, cada item reservando as peças dele (`kits`: código → {peça:
    unidades}; o resto, a própria peça); `disponivel` = {peça: Físico − Reservado}; `codigos` =
    {peça dos livros: código das telas} (dg054@.ci → dg054.ci); `sem_peca` = {código: resultado}
    do item que o Estoque não achou."""
    livro = {"reserva": reserva, "pedidos": {}, "pecas": {}}
    for bid, (numero, itens) in (pedidos or {}).items():
        estado = (estados or {}).get(bid, "viva")
        lidos, vivas = [], {}
        for codigo, q in itens:
            resultado = (sem_peca or {}).get(codigo)
            unidade = {} if resultado else (kits or {}).get(codigo, {codigo: 1})
            pecas = {p: str(u * q) for p, u in unidade.items()}
            lidos.append({
                "codigo": codigo, "quantidade": str(q), "resultado": resultado or "pecas",
                "motivo": None, "pecas": pecas,
            })
            for p, u in unidade.items():
                vivas[p] = vivas.get(p, 0) + u * q
        livro["pedidos"][str(bid)] = {
            "estado": estado,
            "numero": numero,
            "itens": lidos,
            "pecas": {p: str(v) for p, v in vivas.items()} if estado == "viva" else {},
            "pendente": (pendentes or {}).get(bid),
        }
    for p, d in (disponivel or {}).items():
        info: dict = {"codigo": (codigos or {}).get(p, p), "disponivel": str(d)}
        if d < 0:
            info["donos"] = [
                {"bling_id": int(b), "numero": ped["numero"], "quantidade": ped["pecas"][p]}
                for b, ped in sorted(livro["pedidos"].items())
                if p in ped["pecas"]
            ]
        livro["pecas"][p] = info
    return livro


def _responde(livro: dict, ids: list[int]) -> dict:
    """O que a rota da reserva responde para estes pedidos (ver reserva_conferencia)."""
    nao_visto = {"estado": None, "numero": None, "itens": [], "pecas": {}, "pendente": None}
    pedidos = {str(i): livro["pedidos"].get(str(i), nao_visto) for i in ids}
    chaves = {c for p in pedidos.values() for c in p["pecas"]}
    pecas = {c: livro["pecas"].get(c, {"codigo": c, "disponivel": "0"}) for c in chaves}
    return {"reserva": livro["reserva"], "pedidos": pedidos, "pecas": pecas}


def _estoque(monkeypatch, leitura, livro=None) -> _Estoque:
    est = _Estoque(leitura, livro if livro is not None else _livro())

    async def _posicao() -> str:
        return est.leitura.estado

    async def _ler():
        est.leituras += 1
        return est.leitura

    async def _reserva(bling_ids):
        est.reservas.append(sorted(bling_ids))
        return None if est.livro is None else _responde(est.livro, bling_ids)

    original = nf_router._leitura_estoque_venda

    async def _da_trava():
        est.conferencias += 1
        return await original()

    monkeypatch.setattr(saldo_lojas_erp, "estado", _posicao)
    monkeypatch.setattr(saldo_lojas_erp, "ler_saldos", _ler)
    monkeypatch.setattr(nf_router, "_reserva_do_estoque", _reserva)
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


def _espera(razao: str) -> str:
    return f"Estoque de venda: {razao} — o pedido espera a próxima volta"


# ─────────────── as peças puras ───────────────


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


@pytest.mark.parametrize(
    ("codigo", "quantidade"),
    [
        (" dg054.ci ", 1),
        ("b1", Decimal("2.000")),
        ("b1", 2.5),
        ("b1", "3"),
        ("b1", 0),
        ("b1", -1),
        ("b1", None),
        ("b1", "x"),
        ("b1", True),
    ],
)
def test_item_da_reserva_e_a_chave_do_livro(codigo, quantidade):
    """O item do espelho compara com o do livro pela mesma chave (reserva_pedidos._chave_item)."""
    assert nf_router._item_da_reserva(codigo, quantidade) == _chave_item(
        {"codigo": codigo, "quantidade": quantidade}
    )


@pytest.mark.asyncio
async def test_reserva_do_estoque_pergunta_ao_erp_em_lotes(monkeypatch):
    perguntas: list[list[str]] = []
    resposta = {"status": 200, "reserva": [LIGADO_RESERVA, LIGADO_RESERVA]}

    def _erp(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/api/erp-local/estoque/reserva-pedidos/conferencia"
        assert req.headers.get("X-ERP-Actor") == "trava da nf"
        ids = req.url.params["bling_ids"].split(",")
        perguntas.append(ids)
        corpo = {
            "reserva": resposta["reserva"][len(perguntas) - 1],
            "pedidos": {i: {"estado": "viva"} for i in ids},
            "pecas": {},
        }
        return httpx.Response(resposta["status"], json=corpo)

    monkeypatch.setattr(nf_router, "_TRANSPORTE_ERP", httpx.MockTransport(_erp))
    lido = await nf_router._reserva_do_estoque(list(range(1, 502)))
    assert [len(p) for p in perguntas] == [500, 1]
    assert lido["reserva"] == LIGADO_RESERVA and len(lido["pedidos"]) == 501
    # A posição mudou entre as perguntas: não sei.
    perguntas.clear()
    resposta["reserva"] = [LIGADO_RESERVA, "pausada"]
    assert await nf_router._reserva_do_estoque(list(range(1, 502))) is None
    # ERP fora: não sei.
    perguntas.clear()
    resposta["status"] = 500
    assert await nf_router._reserva_do_estoque([1]) is None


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
    assert est.leituras == 0 and est.reservas == []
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
    est = _estoque(
        monkeypatch,
        _leitura({"b1": 0, "c1": -1}, estado=OBSERVAR),
        _livro(
            {
                700001: ("830001", [("b1", 1)]),
                700002: ("830002", [("b1", 1)]),
                700003: ("830003", [("c1", 1)]),
            },
            {"b1": 0, "c1": -1},
        ),
    )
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
    _estoque(
        monkeypatch,
        _leitura({"b1": -1}, estado=OBSERVAR),
        _livro({700001: ("830001", [("b1", 1)]), 700002: ("830002", [("b1", 1)])}, {"b1": -1}),
    )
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
    est = _estoque(
        monkeypatch, _leitura({}, estado=OBSERVAR, completa=False, motivo="sem resposta")
    )
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555)
    await db.commit()
    _usa(monkeypatch, _fake(saldos={555: 3.0}))

    await run_auto_enfileirar_nf()
    fila, _fats = await _estado(db)
    assert fila == ["830001"]
    assert await _motivos(db) == {"830001": None}
    assert est.reservas == []


@pytest.mark.asyncio
async def test_observar_pedido_ainda_nao_reservado_nao_anota_e_segue_o_de_hoje(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """Em Observar, o "esperaria" do Estoque só vai para o log: o pedido segue a trava de hoje."""
    _estoque(monkeypatch, _leitura({"b1": 3}, estado=OBSERVAR))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555)
    await db.commit()
    _usa(monkeypatch, _fake(saldos={555: 3.0}))

    await run_auto_enfileirar_nf()
    fila, _fats = await _estado(db)
    assert fila == ["830001"]
    assert await _motivos(db) == {"830001": None}


# ─────────────── Ligado: pela RESERVA do Estoque (decisão do dono, 10/12 13:40) ───────────────


@pytest.mark.asyncio
async def test_ligado_disponivel_zero_com_a_reserva_do_proprio_pedido_passa(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """O Bling diria −1 (sairia para 83955); o Estoque, 0: o Disponível já desconta a reserva do
    próprio pedido — passa, e o Bling nem é lido."""
    est = _estoque(
        monkeypatch, _leitura({"b1": 0}), _livro({700001: ("830001", [("b1", 1)])}, {"b1": 0})
    )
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
    assert est.reservas == [[700001]]
    assert summary["estoque_venda"] == LIGADO


@pytest.mark.parametrize(
    ("qtds", "vao"),
    [((1, 1, 1), ["830002", "830003"]), ((1, 1, 2), ["830003"])],
)
@pytest.mark.asyncio
async def test_ligado_disponivel_menos_2_com_3_pedidos_vao_os_mais_novos(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, qtds, vao
):
    """Disponível −2: os pedidos mais novos que seguram a peça e somam 2 unidades vão para
    Aguardando Cancelamento (com o recado nas Observações, a marca e o motivo de sempre)."""
    _estoque(
        monkeypatch,
        _leitura({"b1": -2}),
        _livro(
            {700000 + i: (f"83000{i}", [("b1", q)]) for i, q in enumerate(qtds, start=1)},
            {"b1": -2},
        ),
    )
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
async def test_ligado_pedido_que_o_estoque_ainda_nao_reservou_espera(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, relogio: _Relogio
):
    """1 peça, 2 pedidos, e a reserva do 830002 ainda não chegou (ela vem de 2 a 55 s depois): o
    Disponível 0 é só do 830001. Antes, os dois saíam. Agora o 830001 passa e o 830002 espera, com
    o motivo à vista; reservado na volta seguinte (Disponível −1), ele é o mais novo e vai."""
    est = _estoque(
        monkeypatch, _leitura({"b1": 0}), _livro({700001: ("830001", [("b1", 1)])}, {"b1": 0})
    )
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555, dias=2)
    await _seed_qtd(db, numero="830002", sku="b1", bling_id=700002, pid=555, dias=1)
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    summary = await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [] and fila == ["830001"]
    assert fats == {"830001": "processando", "830002": None}
    assert (await _motivos(db))["830002"] == _espera("o Estoque ainda não reservou este pedido")
    assert summary["adiados_estoque"] == 1

    est.livro = _livro(
        {700001: ("830001", [("b1", 1)]), 700002: ("830002", [("b1", 1)])}, {"b1": -1}
    )
    relogio.avanca(6)
    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700002, 83955)]
    assert fila == ["830001"]
    assert fats == {"830001": "processando", "830002": "sem_estoque"}
    assert (await _motivos(db))["830002"] == "Aguardando Cancelamento — saldo negativo: b1"


@pytest.mark.parametrize("pid", [0, None])
@pytest.mark.asyncio
async def test_ligado_item_sem_produto_no_bling_cai_na_mesma_regra(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, relogio: _Relogio, pid
):
    """O item sem produto no Bling (produto.id 0, como o dg091 do 313715) não escapa: sem a
    reserva do Estoque, espera; o Estoque não achou a peça, fica segurado; reservado e sem peça,
    vai para Aguardando Cancelamento como qualquer outro. O Bling não é lido em nenhum caso."""
    est = _estoque(monkeypatch, _leitura({"dg091.sp": -1}))
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="313715", sku="dg091", bling_id=700001, pid=pid)
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    assert (await _estado(db))[0] == []
    assert (await _motivos(db))["313715"] == _espera("o Estoque ainda não reservou este pedido")

    est.livro = _livro(
        {700001: ("313715", [("dg091", 1)])}, sem_peca={"dg091": "nao_encontrado"}
    )
    relogio.avanca(6)
    await run_auto_enfileirar_nf()
    assert (await _estado(db))[0] == []
    assert (await _motivos(db))["313715"] == _espera(
        "o Estoque não achou a peça: dg091 (não está no Estoque)"
    )

    est.livro = _livro(
        {700001: ("313715", [("dg091", 1)])},
        {"dg091@.sp": -1},
        kits={"dg091": {"dg091@.sp": 1}},
        codigos={"dg091@.sp": "dg091.sp"},
    )
    relogio.avanca(6)
    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700001, 83955)] and fila == []
    assert fats == {"313715": "sem_estoque"}
    assert (await _motivos(db))["313715"] == "Aguardando Cancelamento — saldo negativo: dg091"
    assert fake.pedidos_saldos == []


@pytest.mark.parametrize(
    ("livro", "razao"),
    [
        (_livro(reserva="pausada"), "a reserva do Estoque está pausada"),
        (_livro(reserva="desligada"), "a reserva do Estoque está desligada"),
        (None, "a reserva do Estoque não respondeu"),
        (
            _livro({700001: ("830001", [("b1", 1)])}, {"b1": 5}, estados={700001: "desfeita"}),
            "a reserva do Estoque deste pedido está desfeita",
        ),
        (
            _livro({700001: ("830001", [("b1", 1)])}, {"b1": 5}, pendentes={700001: "Bling 429"}),
            "o Estoque não conseguiu reservar (Bling 429)",
        ),
        (
            _livro({700001: ("830001", [("b1", 2)])}, {"b1": 5}),
            "a reserva do Estoque ainda tem os itens de antes",
        ),
    ],
)
@pytest.mark.asyncio
async def test_ligado_sem_a_reserva_certa_ninguem_passa(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, livro, razao
):
    """A reserva pelos pedidos fora de Ligada, o ERP sem resposta, o pedido com a reserva desfeita
    ou presa num erro, ou com a quantidade de antes: o pedido espera, sem marca, com o motivo."""
    est = _estoque(monkeypatch, _leitura({"b1": 5}))
    est.livro = livro
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555)
    await db.commit()
    fake = _fake(saldos={555: 5.0})
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fila == [] and fake.chamadas == [] and fake.pedidos_saldos == []
    assert fats == {"830001": None}
    assert await _motivos(db) == {"830001": _espera(razao)}


@pytest.mark.asyncio
async def test_ligado_kit_pela_reserva_do_estoque(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """k1.ci = p1.ci + 2 × p2.ci, reservado peça a peça. p2.ci com Disponível −2: o kit (mais
    novo) leva as 2 que faltam e vai; o simples mais antigo passa. O motivo traz o código do
    pedido (o kit)."""
    _estoque(
        monkeypatch,
        _leitura({"p1.ci": 3, "p2.ci": -2, "k1.ci": -1}, kits=("k1.ci",)),
        _livro(
            {700001: ("830001", [("p2.ci", 1)]), 700002: ("830002", [("k1.ci", 1)])},
            {"p1.ci": 3, "p2.ci": -2},
            kits={"k1.ci": {"p1.ci": 1, "p2.ci": 2}},
        ),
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
async def test_ligado_83962_segura_a_peca_sem_a_janela_de_30_dias(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """O 830001 em Verificar Cancelamento (83962), de 45 dias atrás, segura a peça (o Estoque o
    reserva): o 830002 em aberto, mais novo, é quem fica sem. O 83962 não é mexido."""
    _estoque(
        monkeypatch,
        _leitura({"b1": -1}),
        _livro({700001: ("830001", [("b1", 1)]), 700002: ("830002", [("b1", 1)])}, {"b1": -1}),
    )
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
    _estoque(
        monkeypatch,
        _leitura({"b1": -1}),
        _livro({700001: ("830001", [("b1", 1)]), 700002: ("830002", [("b1", 1)])}, {"b1": -1}),
    )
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
async def test_ligado_dono_com_etiqueta_ou_na_fila_nunca_fica_sem(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """O 830002 (fora da volta) já está na fila da NF: mesmo sendo o mais novo, fica com a peça;
    a falta é do 830001."""
    _estoque(
        monkeypatch,
        _leitura({"b1": -1}),
        _livro({700001: ("830001", [("b1", 1)]), 700002: ("830002", [("b1", 1)])}, {"b1": -1}),
    )
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555, dias=2)
    await _seed_qtd(
        db, numero="830002", sku="b1", bling_id=700002, pid=555, dias=1, situacao="21"
    )
    db.add(NfFaturamento(pedido_bling="830002", status_faturamento="processando"))
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700001, 83955)]
    assert fila == []
    assert fats["830001"] == "sem_estoque"


@pytest.mark.asyncio
async def test_ligado_codigo_que_o_estoque_nao_tem_segura_o_pedido(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """zz9 não está no Estoque: a reserva tentou e não achou a peça — o pedido fica segurado, com
    o motivo (antes, passava como "não sei"). O b1 do outro pedido, negativo, decide normalmente."""
    _estoque(
        monkeypatch,
        _leitura({"b1": -1}),
        _livro(
            {700001: ("830001", [("zz9", 1)]), 700002: ("830002", [("b1", 1)])},
            {"b1": -1},
            sem_peca={"zz9": "nao_encontrado"},
        ),
    )
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="zz9", bling_id=700001, pid=599, dias=2)
    await _seed_qtd(db, numero="830002", sku="b1", bling_id=700002, pid=555, dias=1)
    await db.commit()
    fake = _fake(saldos={599: -3.0})
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700002, 83955)]
    assert fila == []
    assert fats == {"830001": None, "830002": "sem_estoque"}
    assert (await _motivos(db))["830001"] == _espera(
        "o Estoque não achou a peça: zz9 (não está no Estoque)"
    )
    assert fake.pedidos_saldos == []


@pytest.mark.asyncio
async def test_ligado_troca_e_conferencia_na_mesma_volta_fica_para_a_seguinte(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, relogio: _Relogio
):
    """A Prioridade acabou de trocar o 830002 de b1 para b2 (o espelho já tem b2). O Estoque ainda
    não refez a reserva: o livro tem o 830002 em b1 (Disponível −1, contado no antigo). O 830002
    espera; o 830001, mais antigo, fica com a peça e passa. Refeita, b2 −1: o 830002 vai."""
    est = _estoque(
        monkeypatch,
        _leitura({"b1": -1, "b2": 0}),
        _livro({700001: ("830001", [("b1", 1)]), 700002: ("830002", [("b1", 1)])}, {"b1": -1}),
    )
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
    assert fake.chamadas == [] and fila == ["830001"] and fake.pedidos_saldos == []
    assert fats == {"830001": "processando", "830002": None}
    assert (await _motivos(db))["830002"] == _espera(
        "a reserva do Estoque ainda tem os itens de antes"
    )

    # A volta seguinte, com a reserva refeita (ainda dentro da janela da troca: o livro já tem b2).
    est.livro = _livro(
        {700001: ("830001", [("b1", 1)]), 700002: ("830002", [("b2", 1)])},
        {"b1": 0, "b2": -1},
    )
    relogio.avanca(6)
    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [(700002, 83955)]
    assert fats == {"830001": "processando", "830002": "sem_estoque"}
    assert (await _motivos(db))["830002"] == "Aguardando Cancelamento — saldo negativo: b2"


@pytest.mark.asyncio
async def test_ligado_troca_que_o_espelho_ainda_nao_viu_espera(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """A troca para b2 foi feita agora, mas o espelho e o livro ainda dizem b1: espera a troca
    chegar à reserva (a nota sairia com b2)."""
    _estoque(
        monkeypatch,
        _leitura({"b1": 3, "b2": 5}),
        _livro({700002: ("830002", [("b1", 1)])}, {"b1": 3}),
    )
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830002", sku="b1", bling_id=700002, pid=555)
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
    assert fila == []
    assert await _motivos(db) == {
        "830002": _espera("troca de produto ainda não refeita no Estoque (b2)")
    }


@pytest.mark.asyncio
async def test_ligado_troca_ja_refeita_na_reserva_passa(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    _estoque(
        monkeypatch,
        _leitura({"b1": 3, "b2": 5}),
        _livro({700002: ("830002", [("b2", 1)])}, {"b2": 5}),
    )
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


@pytest.mark.parametrize("situacao_w", ["6", "21"])
@pytest.mark.asyncio
async def test_ligado_dono_com_a_reserva_por_mudar_nao_manda_ninguem_para_83955(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, situacao_w
):
    """Revisão adversarial (10/12): o 830001 (mais antigo) acabou de trocar de b1 para b2; o
    espelho já diz b2, o livro ainda o tem em b1 (Disponível −1). O FIFO apontaria o 830002, mais
    novo — mas, refeita a reserva, b1 fica com 0 e o 830002 tinha a peça. Ninguém vai para 83955
    por b1 nesta volta: o 830002 espera, dizendo de quem. Vale com o 830001 na volta (Em aberto) e
    fora dela (Em digitação, que o Estoque também reserva)."""
    est = _estoque(
        monkeypatch,
        _leitura({"b1": -1, "b2": 3}),
        _livro({700001: ("830001", [("b1", 1)]), 700002: ("830002", [("b1", 1)])}, {"b1": -1}),
    )
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(
        db, numero="830001", sku="b2", bling_id=700001, pid=556, dias=2, situacao=situacao_w
    )
    await _seed_qtd(db, numero="830002", sku="b1", bling_id=700002, pid=555, dias=1)
    db.add(
        MargemAudit(
            pedido_bling="830001", bling_id="700001", sku="b2", acao="sku",
            valor_antigo="b1", valor_novo="b2", origem="prioridade_estoque",
        )
    )
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [] and fila == [] and fake.pedidos_saldos == []
    assert fats["830002"] is None
    assert (await _motivos(db))["830002"] == _espera(
        "a reserva de outro pedido com a peça ainda vai mudar no Estoque (830001)"
    )
    # Fora da volta, o livro dele é lido numa segunda pergunta.
    assert est.reservas[-1] == ([700001] if situacao_w == "21" else [700001, 700002])


@pytest.mark.asyncio
async def test_ligado_flex_mudou_o_armazem_de_saida_espera(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    """Revisão adversarial (10/12): o dg054 (sem tag) nasceu reservado no .ci; a conta passou a
    dizer Flex do .sp. O Estoque vai refazer no .sp (reserva_pedidos._mudou_saida): até lá o
    pedido espera — conferir pelo .ci deixaria sair 2 pedidos para a última peça do .sp."""
    livro = _livro(
        {700001: ("830001", [("dg054", 1)])},
        {"dg054@.ci": 4},
        kits={"dg054": {"dg054@.ci": 1}},
        codigos={"dg054@.ci": "dg054.ci"},
    )
    livro["pedidos"]["700001"]["itens"][0]["saida"] = ""
    _estoque(monkeypatch, _leitura({"dg054.ci": 4, "dg054.sp": 0}), livro)
    await _seed_qtd(db, numero="830001", sku="dg054", bling_id=700001, pid=0)
    db.add(FlexPedido(bling_id=700001, plataforma="ml", lote="sp"))
    await db.commit()

    leitura = _leitura({"dg054.ci": 4, "dg054.sp": 0})
    res = await nf_router._conferir_pelo_estoque(db, ["830001"], leitura)
    assert res.lote == {} and res.adiados == {"830001": ["dg054"]}
    assert res.motivos["830001"] == _espera(
        "a reserva do Estoque ainda tem o armazém do Flex de antes"
    )
    # Refeita no .sp (a saída do livro = a do pedido): confere pela reserva, e passa.
    livro["pedidos"]["700001"]["itens"][0]["saida"] = ".sp"
    res = await nf_router._conferir_pelo_estoque(db, ["830001"], leitura)
    assert res.adiados == {} and res.lote == {}


# ─────────────── Ligado: pelo armazém da reserva, não pela soma do número ───────────────


@pytest.mark.asyncio
async def test_ligado_item_sem_tag_confere_no_armazem_em_que_o_estoque_reservou(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """dg054 (sem tag, base nova) reservado no .ci (dg054@.ci), que está com −1; o número não tem
    saldo em outro armazém (o .cd não conta): o mais novo dos donos vai, com o código do pedido."""
    _estoque(
        monkeypatch,
        _leitura({"dg054.ci": -1, "dg054.sp": 0, "dg054.cd": 7}),
        _livro(
            {700001: ("830001", [("dg054.ci", 1)]), 700002: ("830002", [("dg054", 1)])},
            {"dg054@.ci": -1},
            kits={"dg054.ci": {"dg054@.ci": 1}, "dg054": {"dg054@.ci": 1}},
            codigos={"dg054@.ci": "dg054.ci"},
        ),
    )
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="dg054.ci", bling_id=700001, pid=561, dias=2)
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


@pytest.mark.asyncio
async def test_ligado_reservado_no_armazem_vazio_com_o_numero_em_outro_espera(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """dg054.ci −3 (reservado ali) e o número com 5 no .sp: pela soma passava, pela reserva
    faltaria. Nunca vai para Aguardando Cancelamento com a peça em casa: espera, com o motivo."""
    _estoque(
        monkeypatch,
        _leitura({"dg054.ci": -3, "dg054.sp": 5}),
        _livro({700001: ("830001", [("dg054.ci", 1)])}, {"dg054.ci": -3}),
    )
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="dg054.ci", bling_id=700001, pid=561, dias=1)
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    fila, fats = await _estado(db)
    assert fake.chamadas == [] and fila == []
    assert fats == {"830001": None}
    assert (await _motivos(db))["830001"] == _espera(
        "a reserva está num armazém sem a peça (dg054.ci: Disponível −3), e dg054.sp tem 5 —"
        " falta trocar o armazém do pedido"
    )


@pytest.mark.parametrize(
    "saldos",
    [
        {"dg053.sp": 1, "a001.sp": -1, "a001.ci": 0},
        # Revisão adversarial (10/12): o a001.ci tem 5, mas o kit não monta no .ci (dg053.ci 0,
        # o registro do kit do .ci com 0): o "outro armazém" é pelo item inteiro, e o kit vai.
        {
            "dg053.sp": 1, "a001.sp": -1, "a001.ci": 5, "dg053.ci": 0,
            "dg053.ci+a001.ci": 0, "dg053.sp+a001.sp": -1,
        },
    ],
)
@pytest.mark.asyncio
async def test_ligado_kit_sem_tag_pelas_pecas_que_a_reserva_segura(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch, saldos
):
    """O kit dg053+a001 (sem tag) reservado no .sp, as duas peças ali. a001.sp −1: o kit, mais
    novo, vai; o a001.sp mais antigo passa."""
    _estoque(
        monkeypatch,
        _leitura(saldos, kits=("dg053.ci+a001.ci", "dg053.sp+a001.sp")),
        _livro(
            {700001: ("830001", [("a001.sp", 1)]), 700002: ("830002", [("dg053+a001", 1)])},
            {"dg053.sp": 1, "a001.sp": -1},
            kits={"dg053+a001": {"dg053.sp": 1, "a001.sp": 1}},
        ),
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
async def test_ligado_kit_reservado_no_armazem_vazio_com_o_kit_inteiro_em_outro_espera(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    """O kit do .ci monta 2: o pedido do kit, sem peça no .sp, espera a troca de armazém."""
    _estoque(
        monkeypatch,
        _leitura(
            {"a001.sp": -1, "dg053.ci+a001.ci": 2, "dg053.sp+a001.sp": -1},
            kits=("dg053.ci+a001.ci", "dg053.sp+a001.sp"),
        ),
        _livro(
            {700002: ("830002", [("dg053+a001", 1)])},
            {"dg053.sp": 1, "a001.sp": -1},
            kits={"dg053+a001": {"dg053.sp": 1, "a001.sp": 1}},
        ),
    )
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="930001")
    await _seed_qtd(db, numero="830002", sku="dg053+a001", bling_id=700002, pid=901)
    await db.commit()
    fake = _fake()
    _usa(monkeypatch, fake)

    await run_auto_enfileirar_nf()
    assert fake.chamadas == [] and (await _estado(db))[0] == []
    assert (await _motivos(db))["830002"] == _espera(
        "a reserva está num armazém sem a peça (a001.sp: Disponível −1), e dg053.ci+a001.ci"
        " tem 2 — falta trocar o armazém do pedido"
    )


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
    espera = _espera("leitura incompleta (menos produtos)")
    assert await _motivos(db) == {"830001": espera, "830002": espera}
    assert summary["adiados_estoque"] == 2
    assert "sem_leitura_longa" not in summary
    assert est.reservas == []

    est.leitura = _leitura({"b1": 1})
    est.livro = _livro(
        {700001: ("830001", [("b1", 1)]), 700002: ("830002", [("b1", 1)])}, {"b1": 1}
    )
    relogio.avanca(6)
    await run_auto_enfileirar_nf()
    fila, _fats = await _estado(db)
    assert fila == ["830001", "830002"]
    assert await _motivos(db) == {"830001": None, "830002": None}


@pytest.mark.asyncio
async def test_ligado_erro_na_conta_vale_como_leitura_incompleta(
    db: AsyncSession, admin: User, monkeypatch: pytest.MonkeyPatch
):
    _estoque(
        monkeypatch, _leitura({"b1": -1}), _livro({700001: ("830001", [("b1", 1)])}, {"b1": -1})
    )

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
    assert (await _motivos(db))["830001"] == _espera("leitura incompleta (erro na conferência)")


# ─────────────── o botão Enfileirar (Amazon) ───────────────


@pytest.mark.asyncio
async def test_ligado_amazon_pelo_enfileirar(
    db: AsyncSession, client, admin: User, auth_as, monkeypatch: pytest.MonkeyPatch
):
    """A Amazon só passa pela conferência no botão Enfileirar: em Ligado, a do Estoque."""
    auth_as(admin)
    _estoque(
        monkeypatch,
        _leitura({"b1": -1}),
        _livro({700001: ("830001", [("b1", 1)]), 700002: ("830002", [("b1", 1)])}, {"b1": -1}),
    )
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
    espera = _espera("leitura incompleta (sem resposta)")
    assert r.json()["detail"]["pulados"] == [{"numero": "830001", "motivo": espera}]
    assert fake.chamadas == [] and fake.pedidos_saldos == []
    assert await _motivos(db) == {"830001": espera}
    assert (await db.execute(select(NfCommand))).scalars().all() == []


@pytest.mark.asyncio
async def test_ligado_enfileirar_pedido_ainda_nao_reservado_422_com_o_motivo(
    db: AsyncSession, client, admin: User, auth_as, monkeypatch: pytest.MonkeyPatch
):
    auth_as(admin)
    _estoque(monkeypatch, _leitura({"b1": 5}))
    await _seed_loja(db, admin, plataforma="amazon", bling_store_id="930001")
    await _seed_qtd(db, numero="830001", sku="b1", bling_id=700001, pid=555)
    await db.commit()
    fake = _fake(saldos={555: 5.0})
    _usa(monkeypatch, fake)

    r = await client.post("/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["830001"]})
    assert r.status_code == 422, r.text
    espera = _espera("o Estoque ainda não reservou este pedido")
    assert r.json()["detail"]["pulados"] == [{"numero": "830001", "motivo": espera}]
    assert (await db.execute(select(NfCommand))).scalars().all() == []


@pytest.mark.asyncio
async def test_observar_enfileirar_avisa_o_que_o_estoque_faria(
    db: AsyncSession, client, admin: User, auth_as, monkeypatch: pytest.MonkeyPatch
):
    auth_as(admin)
    _estoque(
        monkeypatch,
        _leitura({"b1": -1}, estado=OBSERVAR),
        _livro({700001: ("830001", [("b1", 1)])}, {"b1": -1}),
    )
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
    """O 310854 (Sinal + Rosa) já reservado pelo Estoque, cada peça no próprio código."""
    livro = _livro(
        {alt.BLING_ID: (alt.NUMERO, [(alt.SINAL, 1), (alt.ROSA, 1)])},
        {k: saldos.get(k, 0) for k in (alt.SINAL, alt.ROSA)},
    )
    return _estoque(monkeypatch, _leitura(saldos, **kw), livro)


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
    0 em 83962 falta — test_m190_aguardando_e_verificar...). Desde 11/12/2026 a troca vale mesmo
    com o produto de antes com estoque (antes: `ja_tem_estoque`)."""
    await alt._cenario(db, monkeypatch, harry, situacao="83962", bling_situacao=83962)
    _estoque_alterar(monkeypatch, {alt.ROSA: 0, alt.SINAL: 4, alt.AZUL_CLARO: 4})
    g = (await client.get(f"{alt.URL}/alteracoes")).json()
    assert g["estoque"][alt.ROSA] == {"disponivel": 0, "falta": False}
    r = await alt._trocar(client)
    assert r.status_code == 201, r.text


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


async def test_alterar_desligado_e_o_de_hoje_e_o_estoque_nem_e_lido(client, db, harry, monkeypatch):
    """Desligado: o Alterar é o test_m190_get_traz_o_estoque... letra por letra (o Bling decide),
    sem leitura do Estoque e sem pergunta ao livro da reserva (o código da M-708 nem roda)."""
    bling = await alt._cenario(db, monkeypatch, harry)
    est = _estoque_alterar(monkeypatch, {alt.ROSA: 5, alt.SINAL: 5}, estado=DESLIGADO)
    g = (await client.get(f"{alt.URL}/alteracoes")).json()
    assert g["estoque"] == {
        alt.SINAL: {"disponivel": 4, "falta": False},
        alt.ROSA: {"disponivel": -1, "falta": True},
    }
    assert "SALDOS" in [c[0] for c in bling.chamadas]
    assert est.leituras == 0 and est.reservas == []


async def test_alterar_ligado_reservado_no_armazem_vazio_mostra_a_falta(
    client, db, harry, monkeypatch
):
    """Pela reserva (decisão do dono, 10/12 13:40): o Rosa reservado no código sem tag, com −1, e
    o mesmo número no .sp com 3. A trava espera ("falta trocar o armazém"); o Alterar mostra a
    falta, com o Disponível do número (2), para a troca resolver."""
    await alt._cenario(db, monkeypatch, harry)
    _estoque_alterar(monkeypatch, {alt.ROSA: -1, f"{alt.ROSA}.sp": 3, alt.SINAL: 4})
    g = (await client.get(f"{alt.URL}/alteracoes")).json()
    assert g["estoque"][alt.ROSA] == {"disponivel": 2, "falta": True}
    assert g["estoque"][alt.SINAL] == {"disponivel": 4, "falta": False}


async def test_alterar_ligado_pedido_ainda_nao_reservado_nao_sabe(client, db, harry, monkeypatch):
    """O Estoque ainda não reservou o pedido: o Alterar não mostra o estoque (os dois None).
    Desde 11/12/2026 a troca não depende do estoque do produto de antes: grava."""
    bling = await alt._cenario(db, monkeypatch, harry)
    est = _estoque_alterar(monkeypatch, {alt.ROSA: -1, alt.SINAL: 4, alt.AZUL_CLARO: 4})
    est.livro = _livro()
    g = (await client.get(f"{alt.URL}/alteracoes")).json()
    assert g["estoque"] == {
        alt.SINAL: {"disponivel": None, "falta": None},
        alt.ROSA: {"disponivel": None, "falta": None},
    }
    r = await alt._trocar(client)
    assert r.status_code == 201, r.text
    assert len(bling.puts()) == 1


async def test_alterar_ligado_o_novo_sem_tag_acha_o_numero(client, db, harry, monkeypatch):
    """O Azul claro só existe no Estoque como .ci (4): a troca para o código sem tag grava."""
    await alt._cenario(db, monkeypatch, harry)
    _estoque_alterar(
        monkeypatch, {alt.ROSA: -1, f"{alt.ROSA}.sp": 0, alt.SINAL: 4, f"{alt.AZUL_CLARO}.ci": 4}
    )
    r = await alt._trocar(client)
    assert r.status_code == 201, r.text
