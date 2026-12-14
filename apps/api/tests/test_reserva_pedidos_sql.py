"""M-540 + M-544 (06/12/2026): as leituras do DaVinci que a reserva pelos pedidos faz
(app/erp_local/reserva_pedidos.py), rodadas DE VERDADE no Postgres (o schema de teste), do jeito
do leitor do ERP (bling_mirror.OwnReader: transação só de leitura, exec_driver_sql, um JSON).

- sql_rodada: as linhas depois do cursor com a situação anterior e a cópia das caixinhas
  (`acoes_previstas` como objeto, como JSON null e como NULL do SQL), o quadro com Retornar/Lançar
  reserva da carga da M-543, os nomes e os pedidos do alvo (os do histórico lido, os `vivas`, os
  `replay` e os em Em aberto/Em digitação/Verificar Cancelamento) pelas colunas de item, com
  primeiro/último e as linhas inteiras só dos `replay`;
- a cópia que a M-543 grava de verdade (pedido_situacao_historico.registrar_troca_davinci), antes
  e depois do marco da carga, inclusive a da linha Inativa (`linha_ativa` false), lida pela
  regra e (`caixinhas_da_troca`) e pelo `replay_pedido`;
- sql_correcao: TODO o histórico por (quando, id), o quadro com ee/le (só para comparar), os
  pedidos em ordem; e o `livro_desejado` de um ERP de teste em cima dessa leitura;
- sql_carga_m543 / sql_marco_m543 / ler_carga_m543: sem a cópia (uma consulta só), com a cópia
  e o marco da carga de verdade, sem marco e desfeita.
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local import reserva_pedidos as rp
from app.erp_local.core import LocalERP
from app.models import BlingOrder, SituacaoBling
from app.models.pedido_situacao import (
    SITUACOES_DA_CARGA,
    TRANSICOES_INICIAIS,
    PedidoTransicao,
)
from app.services import pedido_situacao_historico as psh
from scripts import pedido_transicoes_reserva_carga_m543 as carga
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

S = TEST_SCHEMA
A, B, C, D, E = (9_540_000_001 + i for i in range(5))


# ─────────────── o cenário ───────────────


@pytest_asyncio.fixture(autouse=True)
async def _limpo(db: AsyncSession):
    psh.limpar_memoria()
    await _apagar_copia(db)
    yield
    psh.limpar_memoria()
    await _apagar_copia(db)


async def _apagar_copia(db: AsyncSession) -> None:
    await db.rollback()
    await db.execute(text(f'DROP TABLE IF EXISTS "{S}".{carga.COPIA}'))
    await db.commit()


@pytest_asyncio.fixture
async def quadro(db: AsyncSession):
    """As 13 situações e as 38 transições da carga da M-172 (as três da M-543 vazias, como a 0585
    as cria; a carga da M-543 marca)."""
    for sid, nome in SITUACOES_DA_CARGA.items():
        await db.merge(SituacaoBling(id=sid, nome=nome, ativo=True))
    await db.commit()
    for o, d, ec, ee, le, at in TRANSICOES_INICIAIS:
        db.add(
            PedidoTransicao(
                origem_situacao_id=o,
                destino_situacao_id=d,
                estornar_contas=ec,
                estornar_estoque=ee,
                lancar_estoque=le,
                ativa=at,
            )
        )
    await db.commit()


async def _pedido(db: AsyncSession, bling_id: int, situacao: str, itens, loja=None) -> None:
    """Um pedido do espelho: uma linha de bling_orders por item (`itens` = [(codigo, qtd)];
    codigo None = a linha sem item, que a leitura deixa de fora). `loja` = o número do pedido na
    loja (numeroloja), que a leitura traz desde 14/12/2026 para o pedido ainda não pago."""
    for i, (codigo, qtd) in enumerate(itens):
        db.add(
            BlingOrder(
                id=uuid4(),
                bling_id=bling_id,
                item_index=i,
                numero=str(bling_id)[-6:],
                numeroloja=loja,
                situacao=situacao,
                item_codigo=codigo,
                item_quantidade=qtd,
            )
        )
    await db.commit()


async def _linha_crua(db, bling_id, de, para, quando, acoes: str) -> int:
    """Uma linha do histórico gravada à mão (`acoes` = expressão SQL da cópia: 'NULL' ou
    "'null'::jsonb" ou um objeto)."""
    novo = await db.scalar(
        text(
            f'INSERT INTO "{S}".pedido_situacao_historico (bling_id, numero, de_id, para_id,'
            " quando, usuario_nome, fora_da_tabela, acoes_previstas, origem)"
            f" VALUES (:b, :n, :de, :para, :q, 'teste', false, {acoes}, 'fora') RETURNING id"
        ),
        {"b": bling_id, "n": str(bling_id)[-6:], "de": de, "para": para, "q": quando},
    )
    await db.commit()
    return int(novo)


async def _trocar(bling_id: int, para: int) -> None:
    """A troca pelo DaVinci, gravada pelo registrador da M-173/M-543 de verdade (a cópia das
    caixinhas é a dele)."""
    assert await psh.registrar_troca_davinci(bling_id, para, robo="teste M-540") is True


async def _ler(db: AsyncSession, sql: str):
    """Como o OwnReader do ERP: transação só de leitura, o SQL cru, um valor (JSON)."""
    await db.commit()
    conn = await db.connection()
    await conn.exec_driver_sql("SET TRANSACTION READ ONLY")
    valor = (await conn.exec_driver_sql(sql)).scalar_one()
    await db.rollback()
    return json.loads(valor) if isinstance(valor, str) else valor


async def _ler_carga(db: AsyncSession, *, com_copia: bool) -> dict:
    """ler_carga_m543 com o leitor síncrono do ERP: as respostas lidas antes, pela consulta.
    Sem a cópia só a 1ª existe (a 2ª não pode ser pedida)."""
    respostas = {rp.sql_carga_m543(S): await _ler(db, rp.sql_carga_m543(S))}
    if com_copia:
        respostas[rp.sql_marco_m543(S)] = await _ler(db, rp.sql_marco_m543(S))
    return rp.ler_carga_m543(respostas.__getitem__, S)


def _do(historico, bling_id):
    return [x for x in historico if int(x["bling_id"]) == bling_id]


# ─────────────── a rodada do motor ───────────────


async def test_sql_rodada_le_o_historico_o_quadro_e_os_pedidos_do_alvo(db, quadro):
    await _pedido(db, A, "6", [("m540.a", 2), (None, None), ("m540.b", 1)], loja="8200000000000001")
    await _pedido(db, B, "21", [("m540.a", 1)])
    await _pedido(db, C, "9", [("m540.b", 3)])  # só pelos `vivas` do livro
    await _pedido(db, D, "9", [("m540.b", 1)])  # fora do alvo
    await _pedido(db, E, "15", [("m540.a", 1)])  # linhas sem cópia; no `replay`
    # Antes da carga da M-543: a cópia já tem as chaves novas, vazias (a janela 0585 → carga).
    await _trocar(A, 15)  # Em aberto → Em andamento (LE)
    assert await carga.rodar(db, gravar=True) == 16
    marco = await db.scalar(text(f'SELECT max(gravado_em) FROM "{S}".{carga.COPIA}'))
    await db.commit()
    await _trocar(A, 21)  # Em andamento → Em digitação: Inativa, Retornar reserva depois da carga
    await _trocar(A, 6)  # Em digitação → Em aberto: Lançar reserva
    agora = datetime.now(UTC)
    e1 = await _linha_crua(db, E, 6, 15, agora, "NULL")
    e2 = await _linha_crua(db, E, 15, 83960, agora + timedelta(seconds=1), "'null'::jsonb")

    leitura = await _ler(db, rp.sql_rodada(S, 0, vivas=[C], replay=[E]))
    assert rp._leitura(leitura) is leitura  # a conferência do motor aceita a leitura real

    # O quadro: as caixinhas da carga da M-543.
    q = rp.quadro_de(leitura["quadro"])
    assert len(leitura["quadro"]) == 38
    assert all(set(x) == {"de", "para", "retornar", "lancar", "ativa"} for x in leitura["quadro"])
    assert sorted(k for k, v in q.items() if v.lancar) == [("21", "6"), ("83955", "6"), ("9", "6")]
    assert sum(v.retornar for v in q.values()) == 13
    assert q[("15", "21")] == rp.Linha(True, False, False)  # Inativa, com Retornar
    assert rp.vivas_ok(q) == frozenset({"6", "21", "83962"})
    assert leitura["nomes"]["6"] == "Em aberto" and leitura["nomes"]["83962"]

    # O histórico: em ordem de id, com a situação anterior e a cópia como a M-543 grava.
    h = leitura["historico"]
    assert [x["id"] for x in h] == sorted(x["id"] for x in h)
    assert leitura["maior_id"] == max(x["id"] for x in h) == e2
    assert leitura["inicio_historico"] and leitura["agora"]
    a0, a1, a2 = _do(h, A)
    assert [(x["de_id"], x["para_id"], x["anterior_para"]) for x in (a0, a1, a2)] == [
        (6, 15, None),
        (15, 21, 15),
        (21, 6, 21),
    ]
    assert (a0["acoes_previstas"]["retornar_reserva"], a0["acoes_previstas"]["lancar_estoque"]) == (
        False,
        True,
    )
    assert a1["fora_da_tabela"] is True and a1["acoes_previstas"]["linha_ativa"] is False
    assert a1["acoes_previstas"]["retornar_reserva"] is True
    assert a2["acoes_previstas"]["lancar_reserva"] is True and a2["origem"] == "davinci"
    # SQL NULL e JSON null chegam iguais: sem cópia (decide o quadro atual, D33).
    assert [(x["id"], x["acoes_previstas"]) for x in _do(h, E)] == [(e1, None), (e2, None)]

    # Os pedidos do alvo, pelas colunas de item; as linhas inteiras só dos `replay`.
    pedidos = {int(p["bling_id"]): p for p in leitura["pedidos"]}
    assert set(pedidos) == {A, B, C, E}
    pa = pedidos[A]
    assert pa["itens"] == [
        {"codigo": "m540.a", "quantidade": 2},
        {"codigo": "m540.b", "quantidade": 1},
    ]
    assert (pa["situacao"], pa["numero"], pa["linhas"]) == ("6", str(A)[-6:], None)
    assert pa["primeiro"] == {"id": a0["id"], "de": 6}
    assert (pa["ultimo"]["id"], pa["ultimo"]["para"]) == (a2["id"], 6)
    assert pa["criado_em"] and pa["atualizado_em"]
    # 14/12/2026: o número do pedido na loja (um por pedido, de todas as linhas de item).
    assert pa["numero_loja"] == "8200000000000001" and pedidos[B]["numero_loja"] is None
    assert pedidos[B]["primeiro"] is None and pedidos[B]["ultimo"] is None
    assert pedidos[C]["itens"] == [{"codigo": "m540.b", "quantidade": 3}]
    pe = pedidos[E]
    assert [(x["id"], x["de"], x["para"], x["acoes_previstas"]) for x in pe["linhas"]] == [
        (e1, 6, 15, None),
        (e2, 15, 83960, None),
    ]

    # Depois do cursor: só as linhas novas; os pedidos em Em aberto continuam no alvo.
    depois = await _ler(db, rp.sql_rodada(S, a2["id"]))
    assert [x["id"] for x in depois["historico"]] == [e1, e2]
    assert {int(p["bling_id"]) for p in depois["pedidos"]} == {A, B, E}
    assert depois["maior_id"] == e2

    # A regra e com o marco da carga de verdade (formatos do Postgres, microssegundos).
    c0, c1, c2 = (rp.caixinhas_da_troca(x, marco) for x in (a0, a1, a2))
    assert (c0.fonte, c0.janela, c0.retornar, c0.lancar) == ("derivada", True, True, False)
    assert (c1.fonte, c1.retornar, c1.lancar, c1.linha_ativa) == ("copia", True, False, False)
    assert (c2.fonte, c2.retornar, c2.lancar) == ("copia", False, True)
    assert rp.caixinhas_da_troca(_do(h, E)[0], marco) is None
    nomes = rp._nomes(leitura["nomes"])
    r = rp.replay_pedido(pa, [a0, a1, a2], q, leitura["inicio_historico"], marco, nomes)
    assert (r["viva"], r["situacao"]) == (True, "6")
    assert [(x["fonte"], x["efeito"]) for x in r["linhas"]] == [
        ("derivada", "sai"),
        ("copia", "sai"),
        ("copia", "nasce"),
    ]
    sem_marco = rp.replay_pedido(pa, [a0, a1, a2], q, leitura["inicio_historico"], None, nomes)
    assert [x["fonte"] for x in sem_marco["linhas"]] == ["derivada"] * 3
    r = rp.replay_pedido(pe, pe["linhas"], q, leitura["inicio_historico"], marco, nomes)
    assert [x["fonte"] for x in r["linhas"]] == ["quadro", "quadro"] and r["viva"] is False


async def test_sql_rodada_sem_as_colunas_da_m543_falha_e_o_motor_nao_decide(db, quadro):
    """Sem a 0585 (as colunas de reserva), o Postgres recusa a leitura: a rodada vale como leitura
    que falhou (o motor não decide nada)."""
    await db.execute(text(f'ALTER TABLE "{S}".pedido_transicoes RENAME COLUMN lancar_reserva TO x'))
    await db.commit()
    try:
        with pytest.raises(Exception, match="lancar_reserva"):
            await _ler(db, rp.sql_rodada(S))
        assert (await _ler_carga(db, com_copia=False))["colunas"] is False
    finally:
        await db.rollback()
        await db.execute(
            text(f'ALTER TABLE "{S}".pedido_transicoes RENAME COLUMN x TO lancar_reserva')
        )
        await db.commit()


# ─────────────── a correção ───────────────


async def test_sql_correcao_le_tudo_por_quando_e_o_livro_desejado(db, quadro, tmp_path):
    # As caixinhas de reserva pela regra da carga da M-543, sem a cópia (sem marco).
    await db.execute(
        text(
            f'UPDATE "{S}".pedido_transicoes SET lancar_reserva = (destino_situacao_id = 6),'
            " retornar_reserva = (destino_situacao_id <> 6"
            " AND (estornar_estoque OR lancar_estoque))"
        )
    )
    await db.commit()
    await _pedido(db, A, "6", [("demo.fone", 2)])
    await _pedido(db, B, "9", [("demo.fone", 1)])  # com histórico: entra (21 → 6 → 9: sai)
    await _pedido(db, C, "9", [("demo.fone", 5)])  # sem histórico e fora de 6/21/83962: não
    await _pedido(db, D, "83962", [("demo.aparelho", 1), (None, None)])
    t = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    # Ids fora da ordem do tempo: a correção lê por (quando, id).
    b2 = await _linha_crua(db, B, 6, 9, t + timedelta(minutes=5), "NULL")
    b1 = await _linha_crua(db, B, 21, 6, t, "NULL")
    leitura = await _ler(db, rp.sql_correcao(S))
    assert [x["id"] for x in leitura["historico"]] == [b1, b2]
    assert set(leitura["historico"][0]) == {
        "id",
        "bling_id",
        "numero",
        "de",
        "para",
        "quando",
        "acoes_previstas",
    }
    assert leitura["maior_id"] == max(b1, b2)
    assert rp._instante(leitura["inicio_historico"]) == t
    assert len(leitura["quadro"]) == 38
    linha = next(x for x in leitura["quadro"] if (x["de"], x["para"]) == (6, 15))
    assert linha == {
        "de": 6,
        "para": 15,
        "retornar": True,
        "lancar": False,
        "ee": False,
        "le": True,
        "ativa": True,
    }
    assert [int(p["bling_id"]) for p in leitura["pedidos"]] == [A, B, D]
    assert next(p for p in leitura["pedidos"] if p["bling_id"] == D)["itens"] == [
        {"codigo": "demo.aparelho", "quantidade": 1}
    ]

    # O cálculo do ERP em cima da leitura de verdade (sem marco: tudo pela regra derivada).
    erp = LocalERP(tmp_path / "erp.sqlite3")
    erp.command("seed", "demo.seed", {})
    with erp.connection() as banco:
        d = rp.livro_desejado(banco, leitura)
    assert d["calculo"]["pedidos"] == 3 and d["calculo"]["linhas"] == 2
    assert d["calculo"]["carga_m543_em"] is None
    assert [x[:30] for x in d["avisos"]] == ["sem o marco da carga da M-543:"]
    assert {p["bling_id"]: p["viva"] for p in d["pedidos"].values()} == {
        A: True,
        B: False,
        D: True,
    }
    assert d["alvo"]["demo.fone"] == Decimal(2) and d["alvo"]["demo.aparelho"] == Decimal(1)
    assert d["regra_antiga"]["comparou"] is True
    assert d["caixinhas"]["por_fonte"] == {"quadro": 2}  # sem cópia: o quadro atual (D33)
    assert rp.motivos_da_leitura(leitura, None) == [
        "falta o marco da carga da M-543 (a cópia dela ou --carga-m543-em AAAA-MM-DDTHH:MM:SSZ)"
    ]
    # Sem Lançar reserva em linha nenhuma (a carga da M-543 não gravada ou desfeita): D34.
    await db.execute(text(f'UPDATE "{S}".pedido_transicoes SET lancar_reserva = false'))
    await db.commit()
    vazia = await _ler(db, rp.sql_correcao(S))
    with erp.connection() as banco:
        assert rp.QUADRO_SEM_LANCAR in rp.livro_desejado(banco, vazia)["avisos"]
    assert rp.motivos_da_leitura(vazia, "2026-12-01T07:30:00+00:00") == [
        "nenhuma linha do quadro tem Lançar reserva: grave a carga da M-543 antes"
    ]


# ─────────────── o marco da carga da M-543 ───────────────


async def test_ler_a_carga_da_m543_sem_copia_com_marco_sem_marco_e_desfeita(db, quadro):
    sem = await _ler_carga(db, com_copia=False)  # a 2ª consulta não é pedida
    assert sem == {
        "colunas": True,
        "copia": False,
        "marco": None,
        "linhas": 0,
        "sem_marco": 0,
        "desfeita": False,
    }
    assert await carga.rodar(db, gravar=True) == 16
    marco = await db.scalar(text(f'SELECT max(gravado_em) FROM "{S}".{carga.COPIA}'))
    await db.commit()
    com = await _ler_carga(db, com_copia=True)
    assert (com["colunas"], com["copia"], com["linhas"], com["sem_marco"]) == (True, True, 38, 0)
    assert com["desfeita"] is False
    assert datetime.fromisoformat(com["marco"]) == marco  # com os microssegundos
    leitura = await _ler(db, rp.sql_rodada(S))
    assert rp.motivos_da_leitura(leitura, com["marco"]) == []
    assert rp.motivos_da_leitura(leitura, None) == [
        "falta o marco da carga da M-543 (a cópia dela ou --carga-m543-em AAAA-MM-DDTHH:MM:SSZ)"
    ]
    # Sem o carimbo (o commit da carga passou e o carimbo não): sem marco, a correção para.
    await db.execute(text(f'UPDATE "{S}".{carga.COPIA} SET gravado_em = NULL'))
    await db.commit()
    nulo = await _ler_carga(db, com_copia=True)
    assert (nulo["marco"], nulo["sem_marco"]) == (None, 38)
    # Desfeita: a cópia diz.
    await db.execute(
        text(f'UPDATE "{S}".{carga.COPIA} SET gravado_em = now(), desfeito_em = now()')
    )
    await db.commit()
    assert (await _ler_carga(db, com_copia=True))["desfeita"] is True
