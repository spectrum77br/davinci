# ruff: noqa: S608 — o schema rascunho da migration é o do teste (conftest), não do usuário.
"""O BRINDE AUTOMÁTICO do pedido não pago que foi pago (o dono, 07/12/2026).

"Se a compra foi feita daí já altera no pedidos aqui do DaVinci e Bling adicionando já o
chaveiro … alteração agora é automática pelo sistema." Cobre:

- `brinde.adicionar(..., user=None)`: os mesmos passos do botão, sem pessoa (Observações,
  pino sem autor, trilha, nota, retrato da Margem) e o lock do robô da prioridade;
- a linha "Brinde incluído" em `pedido_alteracoes` (a tela Pedidos), no clique e no
  automático, uma só por pedido;
- `brinde_auto`: a escolha (só banco), a rodada, a memória de cada pedido (o que passa
  espera, o que não passa fica para a pessoa com UMA nota), a chave, a trava e o cron;
- a migration 0589 (as 3 h, a fila adiantada, o lembrete desligado).
"""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text, update

import app.db as _db
from app import worker
from app.config import get_settings
from app.models import AtendimentoAutomacaoRegistro, BlingOrder, MargemAudit
from app.models.atendimento_brinde import AtendimentoBrinde
from app.models.base import Base
from app.models.pedido_situacao import TIPO_PRODUTO_INCLUIDO, PedidoAlteracao
from app.services import pedido_alteracoes
from app.services.advisory_lock import SYNC_NAMESPACE
from app.services.atendimento import brinde, brinde_auto
from app.services.prioridade_estoque import _SWEEP_LOCK_KEY
from tests.test_atendimento_brinde import (  # noqa: F401 — fixtures (_chave_do_upsert, _sem_esperas)
    BLING_ID,
    NUMERO,
    PEDIDO,
    BlingFalso,
    _cenario,
    _chave_do_upsert,
    _ligar,
    _linha,
    _notas,
    _sem_esperas,
)

MIGRATION = (
    Path(__file__).resolve().parents[1] / "alembic/versions/0589_brinde_3h_lembrete_desligado.py"
)


class RedisFalso:
    """Só o que o robô usa. `passar_o_tempo` = as esperas venceram (o TTL)."""

    def __init__(self) -> None:
        self.dados: dict[str, object] = {}
        self.fora_do_ar = False

    def _vivo(self) -> None:
        if self.fora_do_ar:
            raise ConnectionError("redis fora do ar")

    async def get(self, chave):
        self._vivo()
        return self.dados.get(chave)

    async def set(self, chave, valor, *, nx=False, ex=None):
        self._vivo()
        if nx and chave in self.dados:
            return None
        self.dados[chave] = valor
        return True

    async def incr(self, chave):
        self._vivo()
        self.dados[chave] = int(self.dados.get(chave) or 0) + 1
        return self.dados[chave]

    async def expire(self, chave, segundos):
        self._vivo()
        return True

    async def eval(self, _script, _n, chave, token):
        self._vivo()
        if self.dados.get(chave) == token:
            del self.dados[chave]
            return 1
        return 0

    def passar_o_tempo(self) -> None:
        for chave in [k for k in self.dados if ":espera:" in k]:
            del self.dados[chave]

    def chaves(self, tipo: str) -> list[str]:
        return [k for k in self.dados if f":{tipo}:" in k]


@pytest.fixture
def redis_falso(monkeypatch) -> RedisFalso:
    r = RedisFalso()
    monkeypatch.setattr(brinde_auto, "redis", r)
    return r


@pytest.fixture(autouse=True)
def _ligado(monkeypatch):
    monkeypatch.setattr(get_settings(), "atendimento_brinde_auto", True)


async def _linha_de(db, integ_id):
    """A linha do brinde pelo id da loja (o objeto `integ` expira a cada commit)."""
    return await _linha(db, SimpleNamespace(id=integ_id))


async def _alteracoes(db):
    db.expire_all()
    return (
        (await db.execute(select(PedidoAlteracao).where(PedidoAlteracao.numero == NUMERO)))
        .scalars()
        .all()
    )


# ─────────────── adicionar sem pessoa ───────────────


async def test_automatico_poe_o_brinde_sem_pessoa(db, make_user, monkeypatch):
    _, integ, c = await _cenario(db, make_user)
    integ_id = integ.id
    c_id = c.id
    bling = BlingFalso()
    _ligar(monkeypatch, bling)
    r = await brinde.adicionar(db, integ_id, PEDIDO, None)
    assert r["ok"] is True and r["estado"] == "adicionado" and r["sku"] == "a019.sp"
    # Os mesmos passos do botão: um PUT, o corpo do último GET, o total igual.
    assert bling.chamadas.count("put") == 1
    assert bling.chamadas[bling.chamadas.index("put") - 1] == "get"
    corpo = bling.corpos[0]
    assert corpo["itens"][-1]["codigo"] == "a019.sp" and corpo["itens"][-1]["valor"] == 0.01
    assert corpo["desconto"] == {"valor": 10.01, "unidade": "REAL"}
    assert corpo["parcelas"] == [{"id": 5, "valor": 899.0}]
    assert "BRINDE a019.sp (oferta do não pago, automático)" in corpo["observacoes"]
    assert corpo["observacoes"].endswith("obs antiga")

    db.expire_all()
    linhas = (
        (
            await db.execute(
                select(BlingOrder)
                .where(BlingOrder.numero == NUMERO)
                .order_by(BlingOrder.item_index)
            )
        )
        .scalars()
        .all()
    )
    assert [x.item_codigo for x in linhas] == ["dg002.sp", "a019.sp"]
    # Só a linha do brinde aprovada, e sem autor: o celular segue para o robô da Margem.
    assert [x.status for x in linhas] == [None, "Aprovado"]
    assert [x.aprovado_por for x in linhas] == [None, None]
    trilha = (
        (await db.execute(select(MargemAudit).where(MargemAudit.pedido_bling == NUMERO)))
        .scalars()
        .all()
    )
    do_brinde = [t for t in trilha if t.origem == "atendimento_brinde"]
    assert do_brinde and all(t.valor_novo == "Aprovado" for t in do_brinde)
    assert all(t.mudado_por is None for t in do_brinde)
    notas = await _notas(db, c_id)
    assert any("a019.sp" in n and "automático: o pedido da oferta foi pago" in n for n in notas)
    linha = await _linha_de(db, integ_id)
    assert linha.estado == "adicionado" and linha.por is None and linha.bling_id == BLING_ID


def test_a_marca_do_incluir_de_pedidos_vale_para_as_duas_linhas():
    """O "Incluir" de Pedidos reconhece o brinde pelo começo da linha nas Observações: o
    automático não pode mudar esse começo."""
    marca = brinde.linha_observacao("a019.sp", "").split(",")[0]
    assert marca == "BRINDE a019.sp (oferta do não pago"
    assert brinde.linha_observacao("a019.sp", "Ana") == f"{marca}, por Ana)"
    assert brinde.linha_observacao("a019.sp", None) == f"{marca}, automático)"
    item = {"codigo": "a019.sp", "quantidade": 1, "valor": 0.01, "desconto": 0}
    for obs in (brinde.linha_observacao("a019.sp", None), brinde.linha_observacao("a019.sp", "A")):
        pedido = {"itens": [item], "observacoes": f"07/12 - {obs}\nobs antiga"}
        assert pedido_alteracoes.linha_incluida(pedido, "a019.sp") is False
    assert pedido_alteracoes.linha_incluida({"itens": [item], "observacoes": ""}, "a019.sp")


async def test_automatico_espera_o_robo_do_estoque(db, make_user, monkeypatch):
    """O robô da prioridade reescreve o pedido inteiro em Em aberto: com ele na volta, o
    automático não escreve (o clique da pessoa segue como sempre foi)."""
    dono, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    bling = BlingFalso()
    _ligar(monkeypatch, bling)
    async with _db.SessionLocal() as robo:
        await robo.execute(
            text("SELECT pg_advisory_xact_lock(:ns, :key)"),
            {"ns": SYNC_NAMESPACE, "key": _SWEEP_LOCK_KEY},
        )
        with pytest.raises(brinde.BrindeRecusado) as e:
            await brinde.adicionar(db, integ_id, PEDIDO, None)
        assert e.value.code == "robo_ocupado"
        await db.rollback()
        assert bling.chamadas == [] and await _linha_de(db, integ_id) is None
        await db.refresh(dono)
        r = await brinde.adicionar(db, integ_id, PEDIDO, dono)
        assert r["ok"] is True
        await robo.rollback()
    # Com o robô fora da volta, o automático entra (aqui: o brinde já está lá).
    r = await brinde.adicionar(db, integ_id, PEDIDO, None)
    assert r["ok"] is True and r["ja_estava"] is True


async def test_automatico_segura_o_lock_do_robo_ate_o_fim(db, make_user, monkeypatch):
    """Enquanto o automático escreve, o robô da prioridade não começa uma volta."""
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    visto: list[bool] = []

    class Bling(BlingFalso):
        async def update_order(self, bling_id, body):
            async with _db.SessionLocal() as robo:
                visto.append(
                    bool(
                        await robo.scalar(
                            text("SELECT pg_try_advisory_xact_lock(:ns, :key)"),
                            {"ns": SYNC_NAMESPACE, "key": _SWEEP_LOCK_KEY},
                        )
                    )
                )
                await robo.rollback()
            return await super().update_order(bling_id, body)

    _ligar(monkeypatch, Bling())
    assert (await brinde.adicionar(db, integ_id, PEDIDO, None))["ok"] is True
    assert visto == [False]
    async with _db.SessionLocal() as robo:
        assert await robo.scalar(
            text("SELECT pg_try_advisory_xact_lock(:ns, :key)"),
            {"ns": SYNC_NAMESPACE, "key": _SWEEP_LOCK_KEY},
        )
        await robo.rollback()


async def test_retrato_da_margem_sem_autor(db, make_user, monkeypatch):
    """O pino no retrato da Margem (o robô lê de lá): sem pessoa, o autor fica vazio. Antes
    ia o texto "None" e o CAST para uuid derrubava a atualização."""
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    schema = Base.metadata.schema
    tabela = f'"{schema}".retrato_teste_brinde_auto'
    await db.execute(text(f"DROP TABLE IF EXISTS {tabela}"))
    await db.execute(
        text(
            f"CREATE TABLE {tabela} (pedido_bling text, sku text, bling_status_margem text,"
            " aprovado_por uuid, verificado boolean)"
        )
    )
    await db.execute(
        text(f"INSERT INTO {tabela} (pedido_bling, sku) VALUES (:n, 'A019.SP'), (:n, 'dg002.sp')"),
        {"n": NUMERO},
    )
    await db.commit()
    monkeypatch.setattr(brinde.verificar_margem, "SNAPSHOT_TABLE", tabela)
    try:
        _ligar(monkeypatch, BlingFalso())
        assert (await brinde.adicionar(db, integ_id, PEDIDO, None))["ok"] is True
        linhas = (
            await db.execute(
                text(
                    f"SELECT sku, bling_status_margem, aprovado_por, verificado FROM {tabela}"
                    " ORDER BY sku"
                )
            )
        ).all()
        assert [tuple(x) for x in linhas] == [
            ("A019.SP", "Aprovado", None, True),
            ("dg002.sp", None, None, None),
        ]
    finally:
        await db.rollback()
        await db.execute(text(f"DROP TABLE IF EXISTS {tabela}"))
        await db.commit()


# ─────────────── a linha da tela Pedidos ───────────────


async def test_automatico_grava_a_linha_de_pedidos(db, make_user, monkeypatch):
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    _ligar(monkeypatch, BlingFalso())
    await brinde.adicionar(db, integ_id, PEDIDO, None)
    [a] = await _alteracoes(db)
    assert (a.tipo, a.numero, a.bling_id) == (TIPO_PRODUTO_INCLUIDO, NUMERO, BLING_ID)
    assert (a.usuario_id, a.usuario_nome) == (None, "Sistema")
    assert (a.sku_depois, a.nome_depois) == ("a019.sp", "Brinde a019.sp")
    assert (
        a.texto == "Brinde incluído (oferta do não pago): Brinde a019.sp (a019.sp) · Qtd 1 · 0,01"
    )
    assert a.idem_key == f"atendimento_brinde:{integ_id}:{PEDIDO}"
    # O que a tela lê para desenhar a linha e somar aos Produtos e ao Desconto.
    assert a.dados["quantidade"] == 1 and a.dados["valor"] == 0.01
    assert a.dados["origem"] == "atendimento_brinde" and a.dados["automatico"] is True
    assert a.dados["pedido_da_loja"] == PEDIDO and a.dados["situacao"] == "6"
    saida = await pedido_alteracoes.consultar(db, NUMERO, pode=False, pode_incluir_tirar=False)
    [da_tela] = [x for x in saida["alteracoes"] if x["tipo"] == TIPO_PRODUTO_INCLUIDO]
    assert (da_tela["sku_depois"], da_tela["quantidade"], da_tela["valor"]) == ("a019.sp", 1, 0.01)


async def test_clique_grava_a_linha_de_pedidos_no_nome_da_pessoa(db, make_user, monkeypatch):
    dono, integ, _ = await _cenario(db, make_user)
    dono_id, integ_id = dono.id, integ.id
    bling = BlingFalso()
    _ligar(monkeypatch, bling)
    await brinde.adicionar(db, integ_id, PEDIDO, dono)
    [a] = await _alteracoes(db)
    assert a.usuario_id == dono_id and a.usuario_nome and a.usuario_nome != "Sistema"
    assert a.dados["automatico"] is False
    # O clique de novo (e o automático depois dele) não grava a segunda.
    await brinde.adicionar(db, integ_id, PEDIDO, dono)
    await brinde.adicionar(db, integ_id, PEDIDO, None)
    assert len(await _alteracoes(db)) == 1 and bling.chamadas.count("put") == 1


async def test_linha_de_pedidos_nao_dobra_no_incerto_nem_no_incluir(db, make_user, monkeypatch):
    """O `_confirmar` roda de novo depois de um `incerto`, e o mesmo código pode já ter sido
    incluído por Pedidos: a tela soma o valor de cada linha, então é uma só."""
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    bling = BlingFalso()
    bling.depois_do_put = {"total": 899.01}
    _ligar(monkeypatch, bling)
    r = await brinde.adicionar(db, integ_id, PEDIDO, None)
    assert r["ok"] is False and r["estado"] == "incerto"
    assert len(await _alteracoes(db)) == 1
    bling.order["total"] = 899.0
    r = await brinde.adicionar(db, integ_id, PEDIDO, None)
    assert r["ok"] is True and r["ja_estava"] is True
    assert len(await _alteracoes(db)) == 1


async def test_incluir_de_pedidos_ja_gravado_nao_ganha_segunda_linha(db, make_user, monkeypatch):
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    db.add(
        PedidoAlteracao(
            numero=NUMERO,
            bling_id=BLING_ID,
            quando=datetime.now(UTC),
            usuario_nome="Ana",
            tipo=TIPO_PRODUTO_INCLUIDO,
            texto="Produto incluído: Brinde (A019.SP) · Qtd 1 · 0,01",
            sku_depois=" A019.SP",
            dados={"quantidade": 1, "valor": 0.01},
        )
    )
    await db.commit()
    bling = BlingFalso()
    bling.order["itens"].append(
        {"id": 12, "codigo": "a019.sp", "quantidade": 1, "valor": 0.01, "produto": {"id": 9}}
    )
    _ligar(monkeypatch, bling)
    r = await brinde.adicionar(db, integ_id, PEDIDO, None)
    assert r["ok"] is True and r["ja_estava"] is True and "put" not in bling.chamadas
    [a] = await _alteracoes(db)
    assert a.usuario_nome == "Ana"


async def test_falha_na_linha_de_pedidos_nao_desfaz_o_brinde(db, make_user, monkeypatch):
    """Erro de BANCO no INSERT (o CHECK do tipo, no flush): sem o SAVEPOINT a transação
    inteira cairia depois do PUT, e o espelho, o pino e o estado se perderiam."""
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    monkeypatch.setattr(brinde, "TIPO_PRODUTO_INCLUIDO", "Tipo Invalido")
    _ligar(monkeypatch, BlingFalso())
    r = await brinde.adicionar(db, integ_id, PEDIDO, None)
    assert r["ok"] is True and r["estado"] == "adicionado"
    assert await _alteracoes(db) == []
    assert (await _linha_de(db, integ_id)).estado == "adicionado"
    linhas = (
        (
            await db.execute(
                select(BlingOrder)
                .where(BlingOrder.numero == NUMERO)
                .order_by(BlingOrder.item_index)
            )
        )
        .scalars()
        .all()
    )
    assert [(x.item_codigo, x.status) for x in linhas] == [
        ("dg002.sp", None),
        ("a019.sp", "Aprovado"),
    ]
    trilha = (
        (await db.execute(select(MargemAudit).where(MargemAudit.pedido_bling == NUMERO)))
        .scalars()
        .all()
    )
    assert ("atendimento_brinde", "Aprovado") in [(t.origem, t.valor_novo) for t in trilha]


# ─────────────── a lixeira de Pedidos não tira o brinde ───────────────


@pytest.mark.parametrize(
    ("sku", "sku_recebe"),
    [("a019.sp", "dg002.sp"), ("dg002.sp", "a019.sp"), ("A019.SP ", "dg002.sp")],
)
async def test_a_lixeira_de_pedidos_nao_tira_o_brinde_nem_poe_valor_nele(
    db, make_user, monkeypatch, sku, sku_recebe
):
    """Com a linha do brinde em Pedidos, a lixeira passou a existir para ele. Tirar por lá
    deixaria o Atendimento dizendo "adicionado" e a linha BRINDE nas Observações."""
    dono, integ, _ = await _cenario(db, make_user)
    dono_id, integ_id = dono.id, integ.id
    bling = BlingFalso()
    _ligar(monkeypatch, bling)
    r = await brinde.adicionar(db, integ_id, PEDIDO, None)
    assert r["ok"] is True and r["estado"] == "adicionado"
    bling.chamadas.clear()
    with pytest.raises(pedido_alteracoes.AlteracaoRecusada) as e:
        await pedido_alteracoes.tirar_produto(
            db,
            numero=NUMERO,
            sku=sku,
            sku_recebe=sku_recebe,
            idem_key=f"teste-tirar-o-brinde-{sku.strip().lower()}",
            usuario_id=dono_id,
            usuario_nome="Ana",
        )
    await db.rollback()
    assert e.value.code == "brinde_da_oferta" and "a019.sp" in e.value.message.lower()
    assert "put" not in bling.chamadas
    assert [i["codigo"] for i in bling.order["itens"]] == ["dg002.sp", "a019.sp"]
    assert (await _linha_de(db, integ_id)).estado == "adicionado"
    assert [a.tipo for a in await _alteracoes(db)] == [TIPO_PRODUTO_INCLUIDO]


async def test_a_lixeira_segue_valendo_para_o_que_nao_e_brinde(db, make_user):
    """A trava olha só o brinde DESTE pedido: outro código não ouve a frase do brinde."""
    dono, _, _ = await _cenario(db, make_user, itens=(("dg002.sp", 1), ("cap01", 1)))
    dono_id = dono.id
    assert await pedido_alteracoes._e_o_brinde_da_oferta(db, BLING_ID, "cap01") is False
    assert await pedido_alteracoes._e_o_brinde_da_oferta(db, None, "a019.sp") is False
    assert await pedido_alteracoes._e_o_brinde_da_oferta(db, BLING_ID, "") is False
    assert dono_id is not None


# ─────────────── a escolha (só banco) ───────────────


async def _candidatos(db):
    async with _db.SessionLocal() as s:
        return await brinde_auto.pedidos_da_rodada(s)


async def test_escolhe_o_pago_com_oferta_e_sem_brinde(db, make_user):
    _, integ, c = await _cenario(db, make_user)
    integ_id, c_id = integ.id, c.id
    [x] = await _candidatos(db)
    assert (x.integration_id, x.pedido, x.numero, x.conversa_id) == (integ_id, PEDIDO, NUMERO, c_id)


@pytest.mark.parametrize(
    ("cenario", "entra"),
    [
        ({}, True),
        ({"entrou_ha_h": 11.9}, True),
        ({"entrou_ha_h": 0.06}, True),  # 3 min e meio
        # Acabou de entrar: o robô da prioridade de estoque passa primeiro.
        ({"entrou_ha_h": 0.03}, False),
        # Passadas as 12 h a NF já seguiu (a trava solta pelo relógio).
        ({"entrou_ha_h": 12.1}, False),
        ({"oferta": False}, False),
        ({"situacao": "21"}, False),
        ({"situacao": "12"}, False),
        # Sem conversa (o comprador nunca escreveu): entra igual, só não há nota.
        ({"conversa": False}, True),
    ],
)
async def test_quem_entra_na_rodada(db, make_user, cenario, entra):
    await _cenario(db, make_user, **cenario)
    assert bool(await _candidatos(db)) is entra


@pytest.mark.parametrize(
    ("estado_oferta", "entra"),
    [("enviado", True), ("enviando", True), ("revisar", True), ("simulado", False)],
)
async def test_so_a_oferta_que_saiu_de_verdade(db, make_user, estado_oferta, entra):
    await _cenario(db, make_user)
    await db.execute(update(AtendimentoAutomacaoRegistro).values(estado=estado_oferta))
    await db.commit()
    assert bool(await _candidatos(db)) is entra


@pytest.mark.parametrize(
    ("estado", "erro", "entra"),
    [
        ("adicionado", None, False),
        ("dispensado", None, False),
        ("expirado", None, False),
        ("incerto", brinde.TEXTOS["incerto"], True),
        ("incerto", brinde.TEXTOS["espelho_atrasado"], True),
        # O aviso de valores é da pessoa: repetir o clique aceitaria a diferença.
        ("incerto", "Atenção: o total em Pedidos mudou de 899.00 para 899.01.", False),
    ],
)
async def test_quem_ja_tem_linha(db, make_user, estado, erro, entra):
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    db.add(AtendimentoBrinde(integration_id=integ_id, pedido=PEDIDO, estado=estado, erro=erro))
    await db.commit()
    assert bool(await _candidatos(db)) is entra


async def test_oferta_antiga_fica_fora_da_escolha(db, make_user):
    """A consulta roda a cada 2 min: só olha as ofertas da última semana."""
    await _cenario(db, make_user)
    await db.execute(
        update(AtendimentoAutomacaoRegistro).values(
            devido_em=datetime.now(UTC) - brinde_auto.JANELA_DA_OFERTA - timedelta(hours=1)
        )
    )
    await db.commit()
    assert await _candidatos(db) == []
    await db.execute(
        update(AtendimentoAutomacaoRegistro).values(
            devido_em=datetime.now(UTC) - brinde_auto.JANELA_DA_OFERTA + timedelta(hours=1)
        )
    )
    await db.commit()
    assert len(await _candidatos(db)) == 1


async def test_cancelado_antigo_com_o_mesmo_numero_nao_envelhece_o_vivo(db, make_user):
    await _cenario(db, make_user)
    db.add(
        BlingOrder(
            bling_id=BLING_ID + 1,
            item_index=0,
            numero="380001",
            numeroloja=PEDIDO,
            situacao="12",
            item_codigo="dg002.sp",
            item_quantidade=1,
            data=datetime.now(UTC),
            created_at=datetime.now(UTC) - timedelta(days=3),
        )
    )
    await db.commit()
    [x] = await _candidatos(db)
    assert x.numero == NUMERO


# ─────────────── a rodada ───────────────


async def test_rodada_poe_o_brinde_sozinha(db, make_user, monkeypatch, redis_falso):
    _, integ, c = await _cenario(db, make_user)
    integ_id = integ.id
    c_id = c.id
    bling = BlingFalso()
    _ligar(monkeypatch, bling)
    resumo = await brinde_auto.rodada()
    assert (resumo["candidatos"], resumo["tentados"], resumo["adicionados"]) == (1, 1, 1)
    assert resumo["esperam"] == resumo["deixados"] == resumo["falhas"] == resumo["cortados"] == 0
    assert bling.chamadas.count("put") == 1
    linha = await _linha_de(db, integ_id)
    assert linha.estado == "adicionado" and linha.sku == "a019.sp" and linha.por is None
    assert len(await _alteracoes(db)) == 1
    assert any("automático" in n for n in await _notas(db, c_id))
    # A NF está solta e o pedido saiu da rodada: nada mais é chamado.
    assert await brinde.segurados_pela_oferta(db, [NUMERO]) == set()
    bling.chamadas.clear()
    resumo = await brinde_auto.rodada()
    assert (resumo["candidatos"], resumo["tentados"]) == (0, 0) and bling.chamadas == []
    assert redis_falso.dados == {}


async def test_mala_ganha_o_chaveiro(db, make_user, monkeypatch, redis_falso):
    _, integ, _ = await _cenario(
        db, make_user, resumo="1x Mala de bordo ABS", itens=(("b009.20.sp", 1),)
    )
    integ_id = integ.id
    bling = BlingFalso(
        itens=[
            {
                "id": 11,
                "codigo": "b009.20.sp",
                "descricao": "Mala de bordo",
                "quantidade": 1,
                "valor": 909.0,
                "produto": {"id": 501},
            }
        ]
    )
    _ligar(monkeypatch, bling)
    assert (await brinde_auto.rodada())["adicionados"] == 1
    assert (await _linha_de(db, integ_id)).sku == "a075"
    [a] = await _alteracoes(db)
    assert a.sku_depois == "a075"


async def test_o_que_nao_passa_fica_para_a_pessoa_com_uma_nota(
    db, make_user, monkeypatch, redis_falso
):
    _, integ, c = await _cenario(db, make_user)
    integ_id = integ.id
    c_id = c.id
    bling = BlingFalso(nf=123)
    _ligar(monkeypatch, bling)
    resumo = await brinde_auto.rodada()
    assert (resumo["tentados"], resumo["deixados"]) == (1, 1)
    assert resumo["codigos"] == {"nf_emitida": 1}
    assert "put" not in bling.chamadas and await _linha_de(db, integ_id) is None
    notas = await _notas(db, c_id)
    assert len(notas) == 1
    assert notas[0].startswith(f"Brinde: o sistema não conseguiu pôr sozinho no pedido {PEDIDO}.")
    assert brinde.TEXTOS["nf_emitida"] in notas[0]
    # As rodadas seguintes não tocam o pedido nem repetem a nota, mesmo com o tempo passando.
    bling.chamadas.clear()
    for _ in range(3):
        redis_falso.passar_o_tempo()
        resumo = await brinde_auto.rodada()
        assert (resumo["tentados"], resumo["pulados"]) == (0, {"da_pessoa": 1})
    assert bling.chamadas == [] and len(await _notas(db, c_id)) == 1
    assert len(redis_falso.chaves("fim")) == 1


@pytest.mark.parametrize("code", ["sem_oferta", "dispensado"])
async def test_recusa_que_ja_foi_decidida_nao_escreve_nota(
    db, make_user, monkeypatch, redis_falso, code
):
    _, _, c = await _cenario(db, make_user)
    c_id = c.id

    async def _recusa(*a, **kw):
        raise brinde.BrindeRecusado(code)

    monkeypatch.setattr(brinde, "adicionar", _recusa)
    resumo = await brinde_auto.rodada()
    assert resumo["deixados"] == 1 and resumo["codigos"] == {code: 1}
    assert await _notas(db, c_id) == []
    assert (await brinde_auto.rodada())["pulados"] == {"da_pessoa": 1}


async def test_o_que_passa_espera_e_volta(db, make_user, monkeypatch, redis_falso):
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    bling = BlingFalso()
    bling.falha_get = 1
    _ligar(monkeypatch, bling)
    resumo = await brinde_auto.rodada()
    assert (resumo["tentados"], resumo["esperam"]) == (1, 1)
    assert resumo["codigos"] == {"bling_indisponivel": 1}
    assert "put" not in bling.chamadas and await _linha_de(db, integ_id) is None
    # Descansando: a rodada seguinte não chama o Bling.
    bling.chamadas.clear()
    resumo = await brinde_auto.rodada()
    assert (resumo["tentados"], resumo["pulados"]) == (0, {"descansando": 1})
    assert bling.chamadas == []
    # Passado o descanso, o Bling de volta: entra.
    redis_falso.passar_o_tempo()
    resumo = await brinde_auto.rodada()
    assert resumo["adicionados"] == 1 and (await _linha_de(db, integ_id)).estado == "adicionado"


async def test_margem_em_analise_espera_sem_nota_e_sem_bling(
    db, make_user, monkeypatch, redis_falso
):
    _, _, c = await _cenario(db, make_user, pino="Pendente")
    c_id = c.id
    bling = BlingFalso()
    _ligar(monkeypatch, bling)
    resumo = await brinde_auto.rodada()
    assert resumo["esperam"] == 1 and resumo["codigos"] == {"margem_em_analise": 1}
    assert bling.chamadas == [] and await _notas(db, c_id) == []


async def test_sem_saldo_avisa_uma_vez_e_segue_tentando(db, make_user, monkeypatch, redis_falso):
    _, integ, c = await _cenario(db, make_user)
    integ_id = integ.id
    c_id = c.id
    bling = BlingFalso(saldos={"a019.sp": 0, "a019.cd": 0})
    _ligar(monkeypatch, bling)
    for _ in range(3):
        resumo = await brinde_auto.rodada()
        assert resumo["esperam"] == 1 and resumo["codigos"] == {"sem_saldo": 1}
        redis_falso.passar_o_tempo()
    notas = await _notas(db, c_id)
    # M-1027: a nota diz o nº da plataforma, nunca o do Bling.
    assert len(notas) == 1 and "Sem saldo do brinde" in notas[0] and PEDIDO in notas[0]
    assert NUMERO not in notas[0] and "Bling" not in notas[0]
    assert "put" not in bling.chamadas
    # Chegou o brinde: a rodada seguinte põe.
    bling.saldos["a019.cd"] = 5
    assert (await brinde_auto.rodada())["adicionados"] == 1
    assert (await _linha_de(db, integ_id)).sku == "a019.cd"


async def test_put_sem_resposta_tenta_tres_vezes_e_deixa(db, make_user, monkeypatch, redis_falso):
    _, integ, c = await _cenario(db, make_user)
    integ_id = integ.id
    c_id = c.id
    monkeypatch.setattr(brinde, "FOLGA_INCERTO", timedelta(0))
    bling = BlingFalso()
    bling.falha_put = "timeout"
    _ligar(monkeypatch, bling)
    for vez in (1, 2):
        resumo = await brinde_auto.rodada()
        assert resumo["esperam"] == 1 and resumo["codigos"] == {"incerto": 1}, vez
        assert (await _linha_de(db, integ_id)).estado == "incerto"
        assert await _notas(db, c_id) == []
        # Descansa antes de voltar (o PUT pode chegar depois).
        assert (await brinde_auto.rodada())["pulados"] == {"descansando": 1}
        redis_falso.passar_o_tempo()
    resumo = await brinde_auto.rodada()
    assert resumo["deixados"] == 1 and resumo["codigos"] == {"incerto_esgotado": 1}
    assert bling.chamadas.count("put") == brinde_auto.MAX_INCERTOS == 3
    notas = await _notas(db, c_id)
    assert len(notas) == 1 and "não confirmou a inclusão depois de 3 tentativas" in notas[0]
    redis_falso.passar_o_tempo()
    assert (await brinde_auto.rodada())["pulados"] == {"da_pessoa": 1}
    assert bling.chamadas.count("put") == 3
    # A NF segue segura (o brinde pode estar lá) até a pessoa conferir ou as 12 h.
    assert await brinde.segurados_pela_oferta(db, [NUMERO]) == {NUMERO}


async def test_put_sem_resposta_que_valeu_a_rodada_seguinte_confirma_sem_put(
    db, make_user, monkeypatch, redis_falso
):
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    bling = BlingFalso()
    bling.falha_put = "timeout"
    _ligar(monkeypatch, bling)
    assert (await brinde_auto.rodada())["codigos"] == {"incerto": 1}
    # O PUT chegou depois: o Bling passa a mostrar o brinde.
    bling.order["itens"].append(
        {"id": 99, "codigo": "a019.sp", "quantidade": 1, "valor": 0.01, "produto": {"id": 9}}
    )
    redis_falso.passar_o_tempo()
    assert (await brinde_auto.rodada())["adicionados"] == 1
    assert bling.chamadas.count("put") == 1
    assert (await _linha_de(db, integ_id)).estado == "adicionado"


async def test_dentro_da_folga_do_incerto_so_espera(db, make_user, monkeypatch, redis_falso):
    _, _, _ = await _cenario(db, make_user)
    bling = BlingFalso()
    bling.falha_put = "timeout"
    _ligar(monkeypatch, bling)
    assert (await brinde_auto.rodada())["codigos"] == {"incerto": 1}
    redis_falso.passar_o_tempo()
    # Ainda nos 2 min do `incerto`: confere pelo GET e não repete o PUT, nem conta tentativa.
    resumo = await brinde_auto.rodada()
    assert resumo["esperam"] == 1 and resumo["codigos"] == {"espere_incerto": 1}
    assert bling.chamadas.count("put") == 1
    [contador] = redis_falso.chaves("incertos")
    assert redis_falso.dados[contador] == 1


async def test_valores_que_mudam_ficam_para_a_pessoa(db, make_user, monkeypatch, redis_falso):
    _, integ, c = await _cenario(db, make_user)
    integ_id = integ.id
    c_id = c.id
    bling = BlingFalso()
    bling.depois_do_put = {"total": 899.01}
    _ligar(monkeypatch, bling)
    resumo = await brinde_auto.rodada()
    assert resumo["deixados"] == 1 and resumo["codigos"] == {"valores_divergem": 1}
    linha = await _linha_de(db, integ_id)
    assert linha.estado == "incerto" and linha.erro.startswith("Atenção: o total em Pedidos mudou")
    notas = await _notas(db, c_id)
    assert len(notas) == 1 and "Atenção: o total em Pedidos mudou" in notas[0]
    # Não é o robô que aceita a diferença: o pedido sai da escolha e a NF segue segura.
    redis_falso.dados.clear()
    bling.chamadas.clear()
    resumo = await brinde_auto.rodada()
    assert resumo["candidatos"] == 0 and bling.chamadas == []
    assert await brinde.segurados_pela_oferta(db, [NUMERO]) == {NUMERO}


async def test_erro_inesperado_nao_para_a_rodada_e_descansa(
    db, make_user, monkeypatch, redis_falso
):
    await _cenario(db, make_user)

    async def _quebra(*a, **kw):
        raise RuntimeError("inesperado")

    monkeypatch.setattr(brinde, "adicionar", _quebra)
    resumo = await brinde_auto.rodada()
    assert (resumo["tentados"], resumo["falhas"]) == (1, 1)
    assert resumo["codigos"] == {"erro_interno": 1}
    assert (await brinde_auto.rodada())["pulados"] == {"descansando": 1}


async def test_robo_do_estoque_na_volta_corta_a_rodada_sem_descanso(
    db, make_user, monkeypatch, redis_falso
):
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    bling = BlingFalso()
    _ligar(monkeypatch, bling)
    async with _db.SessionLocal() as robo:
        await robo.execute(
            text("SELECT pg_advisory_xact_lock(:ns, :key)"),
            {"ns": SYNC_NAMESPACE, "key": _SWEEP_LOCK_KEY},
        )
        resumo = await brinde_auto.rodada()
        await robo.rollback()
    assert resumo["esperam"] == 1 and resumo["codigos"] == {"robo_ocupado": 1}
    assert bling.chamadas == [] and redis_falso.dados == {}
    # A rodada seguinte (2 min depois) tenta de novo, sem descanso.
    assert (await brinde_auto.rodada())["adicionados"] == 1
    assert (await _linha_de(db, integ_id)).estado == "adicionado"


async def test_sem_memoria_o_robo_nao_toca_no_pedido(db, make_user, monkeypatch, redis_falso):
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    bling = BlingFalso()
    _ligar(monkeypatch, bling)
    redis_falso.fora_do_ar = True
    resumo = await brinde_auto.rodada()
    assert (resumo["tentados"], resumo["pulados"]) == (0, {"sem_memoria": 1})
    assert bling.chamadas == [] and await _linha_de(db, integ_id) is None
    # O cron nem começa a rodada sem o Redis.
    assert await brinde_auto.atendimento_brinde_auto({}) is None
    assert bling.chamadas == []


async def test_limite_da_rodada(db, make_user, monkeypatch, redis_falso):
    await _cenario(db, make_user)
    bling = BlingFalso()
    _ligar(monkeypatch, bling)
    resumo = await brinde_auto.rodada(limite=0)
    assert (resumo["tentados"], resumo["cortados"]) == (0, 1) and bling.chamadas == []
    resumo = await brinde_auto.rodada(orcamento_s=0.0)
    assert (resumo["tentados"], resumo["cortados"]) == (0, 1) and bling.chamadas == []


def _dois_pedidos(monkeypatch, respostas: dict[str, object]) -> list[str]:
    """Dois pedidos na escolha e um `adicionar` que responde por pedido → a ordem das chamadas."""
    candidatos = [
        brinde_auto.Candidato(
            integration_id=uuid4(), pedido=p, numero=f"39000{i}", conversa_id=None
        )
        for i, p in enumerate(("PED-A", "PED-B"), 1)
    ]
    monkeypatch.setattr(brinde_auto, "pedidos_da_rodada", AsyncMock(return_value=candidatos))
    chamados: list[str] = []

    async def _adicionar(session, integration_id, pedido, user, sku=None, *, antes=None):
        chamados.append(pedido)
        resposta = respostas[pedido]
        if isinstance(resposta, Exception):
            raise resposta
        return resposta

    monkeypatch.setattr(brinde, "adicionar", _adicionar)
    return chamados


_POSTO = {"ok": True, "estado": "adicionado", "mensagem": "Brinde a019.sp adicionado."}


async def test_o_erro_de_um_pedido_nao_tira_o_brinde_do_seguinte(db, monkeypatch, redis_falso):
    chamados = _dois_pedidos(monkeypatch, {"PED-A": RuntimeError("inesperado"), "PED-B": _POSTO})
    resumo = await brinde_auto.rodada()
    assert chamados == ["PED-A", "PED-B"]
    assert (resumo["tentados"], resumo["falhas"], resumo["adicionados"]) == (2, 1, 1)
    assert resumo["cortados"] == 0 and resumo["codigos"] == {"erro_interno": 1}


async def test_o_limite_corta_no_segundo_pedido(db, monkeypatch, redis_falso):
    chamados = _dois_pedidos(monkeypatch, {"PED-A": _POSTO, "PED-B": _POSTO})
    resumo = await brinde_auto.rodada(limite=1)
    assert chamados == ["PED-A"]
    assert (resumo["tentados"], resumo["cortados"], resumo["adicionados"]) == (1, 1, 1)


async def test_robo_do_estoque_no_primeiro_nao_chama_o_segundo(db, monkeypatch, redis_falso):
    chamados = _dois_pedidos(
        monkeypatch, {"PED-A": brinde.BrindeRecusado("robo_ocupado"), "PED-B": _POSTO}
    )
    resumo = await brinde_auto.rodada()
    assert chamados == ["PED-A"]
    assert (resumo["tentados"], resumo["cortados"], resumo["esperam"]) == (1, 1, 1)
    assert resumo["codigos"] == {"robo_ocupado": 1} and redis_falso.dados == {}


# ─────────────── os valores entre uma tentativa e a seguinte ───────────────

# O Bling refez o total E a parcela (a soma fecha): só o retrato de antes do PUT pega.
_COERENTE = {"total": 899.01, "parcelas": [{"id": 5, "valor": 899.01}]}


async def test_put_sem_resposta_que_mudou_o_total_e_da_pessoa(
    db, make_user, monkeypatch, redis_falso
):
    _, integ, c = await _cenario(db, make_user)
    integ_id, c_id = integ.id, c.id
    bling = BlingFalso()
    bling.falha_put = "timeout_aplica"
    bling.depois_do_put = dict(_COERENTE)
    _ligar(monkeypatch, bling)
    monkeypatch.setattr(brinde, "ESPERAS_CONFERENCIA_S", ())  # a conferência não vê o brinde
    r1 = await brinde_auto.rodada()
    assert r1["codigos"] == {"incerto": 1}
    [chave] = redis_falso.chaves("antes")
    assert json.loads(redis_falso.dados[chave]) == {
        "total": "899.00",
        "parcelas": [{"valor": "899.00"}],
    }
    redis_falso.passar_o_tempo()
    r2 = await brinde_auto.rodada()
    assert (r2["adicionados"], r2["deixados"]) == (0, 1)
    assert r2["codigos"] == {"valores_divergem": 1}
    linha = await _linha_de(db, integ_id)
    assert linha.estado == "incerto"
    assert linha.erro.startswith("Atenção: o total em Pedidos mudou de 899.00 para 899.01")
    # A NF não sai, o PUT não se repete e a pessoa é avisada uma vez.
    assert await brinde.segurados_pela_oferta(db, [NUMERO]) == {NUMERO}
    assert bling.chamadas.count("put") == 1
    notas = await _notas(db, c_id)
    assert sum("não conseguiu pôr sozinho" in n for n in notas) == 1
    assert (await brinde_auto.rodada())["candidatos"] == 0


async def test_sem_o_retrato_guardado_vale_a_soma(db, make_user, monkeypatch, redis_falso):
    """O Redis perdeu o retrato: a conferência é a de antes (as parcelas somam o total)."""
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    bling = BlingFalso()
    bling.falha_put = "timeout_aplica"
    bling.depois_do_put = {"total": 899.01}  # as parcelas ficam como foram no corpo
    _ligar(monkeypatch, bling)
    monkeypatch.setattr(brinde, "ESPERAS_CONFERENCIA_S", ())
    assert (await brinde_auto.rodada())["codigos"] == {"incerto": 1}
    for chave in redis_falso.chaves("antes"):
        del redis_falso.dados[chave]
    redis_falso.passar_o_tempo()
    r2 = await brinde_auto.rodada()
    assert r2["codigos"] == {"valores_divergem": 1}
    assert "as parcelas não somam o total" in (await _linha_de(db, integ_id)).erro


async def test_espelho_que_falha_nao_esconde_o_aviso_dos_valores(
    db, make_user, monkeypatch, redis_falso
):
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    bling = BlingFalso()
    bling.depois_do_put = dict(_COERENTE)
    _ligar(monkeypatch, bling)

    async def _quebra(*a, **kw):
        raise RuntimeError("espelho")

    monkeypatch.setattr(brinde.bling_orders_svc, "upsert_order", _quebra)
    resumo = await brinde_auto.rodada()
    assert (resumo["deixados"], resumo["codigos"]) == (1, {"valores_divergem": 1})
    linha = await _linha_de(db, integ_id)
    assert linha.estado == "incerto" and linha.erro.startswith("Atenção: o total em Pedidos mudou")
    assert await brinde.segurados_pela_oferta(db, [NUMERO]) == {NUMERO}
    assert (await brinde_auto.rodada())["candidatos"] == 0


async def test_o_botao_nao_leva_o_retrato_na_resposta(db, make_user, monkeypatch):
    dono, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    bling = BlingFalso()
    bling.falha_put = "timeout"
    _ligar(monkeypatch, bling)
    monkeypatch.setattr(brinde, "ESPERAS_CONFERENCIA_S", ())
    r = await brinde.adicionar(db, integ_id, PEDIDO, dono)
    assert r["ok"] is False and "antes" not in r


# ─────────────── a chave, a trava e o cron ───────────────


async def test_desligado_nao_le_nem_o_banco(db, make_user, monkeypatch, redis_falso):
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    bling = BlingFalso()
    _ligar(monkeypatch, bling)
    monkeypatch.setattr(get_settings(), "atendimento_brinde_auto", False)
    escolha = AsyncMock(return_value=[])
    monkeypatch.setattr(brinde_auto, "pedidos_da_rodada", escolha)
    assert brinde_auto.ligado() is False
    assert await brinde_auto.rodada() is None
    assert await brinde_auto.atendimento_brinde_auto({}) is None
    escolha.assert_not_awaited()
    assert bling.chamadas == [] and redis_falso.dados == {}
    assert await _linha_de(db, integ_id) is None


async def test_desligar_no_meio_para_antes_do_pedido_seguinte(
    db, make_user, monkeypatch, redis_falso
):
    await _cenario(db, make_user)
    bling = BlingFalso()
    _ligar(monkeypatch, bling)
    estados = iter([True, False])
    monkeypatch.setattr(brinde_auto, "ligado", lambda: next(estados))
    resumo = await brinde_auto.rodada()
    assert (resumo["tentados"], resumo["cortados"]) == (0, 1) and bling.chamadas == []


async def test_rodada_ocupada_sai_na_hora_e_a_trava_e_solta(
    db, make_user, monkeypatch, redis_falso
):
    _, integ, _ = await _cenario(db, make_user)
    integ_id = integ.id
    bling = BlingFalso()
    _ligar(monkeypatch, bling)
    chave = brinde_auto._CHAVE_RODADA.format(get_settings().database_schema)
    redis_falso.dados[chave] = "outra-rodada"
    assert await brinde_auto.atendimento_brinde_auto({}) is None
    assert bling.chamadas == [] and await _linha_de(db, integ_id) is None
    del redis_falso.dados[chave]
    resumo = await brinde_auto.atendimento_brinde_auto({})
    assert resumo is not None and resumo["adicionados"] == 1
    assert chave not in redis_falso.dados


async def test_cron_nunca_levanta(monkeypatch, redis_falso):
    async def _quebra(**kw):
        raise RuntimeError("banco fora do ar")

    monkeypatch.setattr(brinde_auto, "rodada", _quebra)
    assert await brinde_auto.atendimento_brinde_auto({}) is None
    chave = brinde_auto._CHAVE_RODADA.format(get_settings().database_schema)
    assert chave not in redis_falso.dados


async def test_worker_respeita_a_chave(monkeypatch):
    s = worker._settings
    rodada = AsyncMock(return_value={"tentados": 0})
    monkeypatch.setattr(brinde_auto, "atendimento_brinde_auto", rodada)
    monkeypatch.setattr(s, "atendimento_brinde_auto", False)
    assert await worker.atendimento_brinde_auto({}) is None
    rodada.assert_not_awaited()
    monkeypatch.setattr(s, "atendimento_brinde_auto", True)
    assert await worker.atendimento_brinde_auto({}) == {"tentados": 0}
    rodada.assert_awaited_once()


def test_chave_nasce_ligada():
    """É o pedido do dono (07/12/2026): o deploy liga; `false` volta a depender do botão."""
    from app.config import Settings

    assert Settings.model_fields["atendimento_brinde_auto"].default is True


def test_cron_no_worker():
    crons = {c.name: c for c in worker.WorkerSettings.cron_jobs}
    ba = crons["cron:atendimento_brinde_auto"]
    assert ba.coroutine is worker.atendimento_brinde_auto
    # Minutos pares, segundo 30: o robô da prioridade de estoque começa no segundo 0 dos
    # ímpares, e nenhum pedido daqui começa depois de 15 s.
    assert ba.minute == worker._ATENDIMENTO_BRINDE_AUTO_MINUTOS == set(range(0, 60, 2))
    assert ba.second == 30 and brinde_auto.ORCAMENTO_S <= 20
    prioridade = crons["cron:prioridade_estoque_tick"]
    assert not prioridade.minute & ba.minute
    assert not ba.run_at_startup
    # A trava da rodada dura o `timeout`: o job morto não segura a próxima.
    assert ba.timeout_s == brinde_auto.RODADA_TTL_S == 300
    funcoes = {getattr(f, "coroutine", f): f for f in worker.WorkerSettings.functions}
    assert funcoes[worker.atendimento_brinde_auto].max_tries == 1
    # A janela do robô é a da trava da NF, e a memória dura mais que ela.
    assert brinde_auto.MEMORIA_S > brinde._prazo().total_seconds()
    assert brinde_auto.ESPERAS["incerto"] >= brinde.FOLGA_INCERTO.total_seconds()


# ─────────────── a migration 0589 ───────────────


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0589", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0589_depois_da_0588_e_uma_ponta_so():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    raiz = Path(__file__).resolve().parents[1]
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (
        "0589_brinde_3h_lembrete_desligado",
        "0588_flex_pedido_anuncios",
    )
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    (ponta,) = script.get_heads()
    assert mod.revision in {r.revision for r in script.iterate_revisions(ponta, "base")}
    # Os códigos da migration são os do catálogo.
    from app.services.atendimento import automacoes_catalogo as cat
    from app.services.atendimento.constantes import AUTOMACOES_BRINDE

    assert set(mod.OFERTAS) == set(AUTOMACOES_BRINDE)
    for codigo in mod.OFERTAS:
        assert cat.CATALOGO[codigo].atraso_min == mod.ATRASO_NOVO == 180
    for codigo in mod.LEMBRETES:
        assert cat.CATALOGO[codigo].tipo == cat.TIPO_NAO_PAGO_LEMBRETE


async def _passo(db, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def test_migration_0589_as_3_h_a_fila_e_o_lembrete(db):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0589"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for t in (mod.REGRAS, mod.FILA):
        await db.execute(text(f'CREATE TABLE "{rascunho}".{t} (LIKE "{modelo}".{t} INCLUDING ALL)'))
    lojas = {
        n: (await db.execute(text("SELECT gen_random_uuid()"))).scalar_one()
        for n in ("a", "b", "c")
    }

    async def regra(automacao, loja, modo, atraso, plataforma="shopee"):
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".{mod.REGRAS} (id, automacao, integration_id,'
                " plataforma, modo, atraso_min, ligada_desde, enviar_desde, partes, condicoes,"
                " versao, created_at, updated_at)"
                " VALUES (gen_random_uuid(), :a, :i, :p, CAST(:m AS text), :t,"
                " CASE WHEN CAST(:m AS text) <> 'desligado' THEN now() - interval '30 days' END,"
                " CASE WHEN CAST(:m AS text) = 'enviar' THEN now() - interval '20 days' END,"
                " '[]'::jsonb, '{}'::jsonb, 1, now() - interval '30 days',"
                " now() - interval '30 days')"
            ),
            {"a": automacao, "i": lojas[loja], "p": plataforma, "m": modo, "t": atraso},
        )

    await regra("shopee_nao_pago_brinde", "a", "enviar", 1200)
    await regra("shopee_nao_pago_brinde", "b", "simular", 1200)
    # Ajustada à mão: fica como está, ela e a fila dela.
    await regra("shopee_nao_pago_brinde", "c", "enviar", 600)
    await regra("tiktok_nao_pago_brinde", "a", "enviar", 1200, "tiktok")
    await regra("shopee_nao_pago_lembrete", "a", "enviar", 180)
    await regra("shopee_nao_pago_lembrete", "b", "simular", 180)
    await regra("shopee_nao_pago_lembrete", "c", "desligado", 180)
    await regra("tiktok_nao_pago_lembrete", "a", "enviar", 180, "tiktok")
    # Outra automação de 1200 minutos não é da conta desta migration.
    await regra("shopee_nao_pago", "a", "enviar", 1200)

    async def fila(chave, automacao, loja, estado, ha_h, devido_em_h, com_evento=True):
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".{mod.FILA} (id, automacao, integration_id, plataforma,'
                " alvo, chave, pedido, evento_em, visto_em, devido_em, estado, mensagem_ids,"
                " tentativas, created_at, updated_at) VALUES (gen_random_uuid(), :a, :i, 'shopee',"
                " 'pedido', :c, :c,"
                " CASE WHEN :ev THEN now() - make_interval(mins => :ha) END, now(),"
                " now() + make_interval(mins => :dev), :e, '[]'::jsonb, 0,"
                " now() - interval '1 day', now() - interval '1 day')"
            ),
            {
                "a": automacao,
                "i": lojas[loja],
                "c": chave,
                "ev": com_evento,
                "ha": int(ha_h * 60),
                "dev": int(devido_em_h * 60),
                "e": estado,
            },
        )

    brinde_s = "shopee_nao_pago_brinde"
    # Pedido de 10 h atrás, marcado para daqui a 10 h: sai agora.
    await fila("velho", brinde_s, "a", "agendado", 10, 10)
    # Pedido de 1 h atrás, marcado para daqui a 19 h: passa para daqui a 2 h.
    await fila("novo", brinde_s, "a", "agendado", 1, 19)
    # Já venceria antes das 3 h novas (a véspera de uma loja): fica como está.
    await fila("cedo", brinde_s, "a", "agendado", 1, 0.5)
    await fila("enviado", brinde_s, "a", "enviado", 10, 10)
    await fila("sem-evento", brinde_s, "a", "agendado", 10, 10, com_evento=False)
    await fila("da-600", brinde_s, "c", "agendado", 10, 10)
    await fila("simular", brinde_s, "b", "agendado", 10, 10)
    await fila("tiktok", "tiktok_nao_pago_brinde", "a", "agendado", 5, 15)
    await fila("lembrete", "shopee_nao_pago_lembrete", "a", "agendado", 1, 2)
    await db.commit()

    async def regras():
        linhas = await db.execute(
            text(
                "SELECT automacao, integration_id, modo, atraso_min, ligada_desde IS NOT NULL,"
                f' enviar_desde IS NOT NULL FROM "{rascunho}".{mod.REGRAS}'
            )
        )
        nomes = {v: k for k, v in lojas.items()}
        return {(x[0], nomes[x[1]]): tuple(x[2:]) for x in linhas}

    async def filas():
        linhas = await db.execute(
            text(
                "SELECT chave, estado, round(extract(epoch FROM devido_em - now()) / 60),"
                f" updated_at > now() - interval '1 hour' FROM \"{rascunho}\".{mod.FILA}"
            )
        )
        return {x[0]: (x[1], int(x[2]), x[3]) for x in linhas}

    mod.SCHEMA = rascunho
    try:
        await _passo(db, mod, "upgrade")
        r = await regras()
        # A oferta em 3 h, com o modo e as datas como estavam.
        assert r[(brinde_s, "a")] == ("enviar", 180, True, True)
        assert r[(brinde_s, "b")] == ("simular", 180, True, False)
        assert r[(brinde_s, "c")] == ("enviar", 600, True, True)
        assert r[("tiktok_nao_pago_brinde", "a")] == ("enviar", 180, True, True)
        # O lembrete desligado, como o Desligar da tela.
        assert r[("shopee_nao_pago_lembrete", "a")] == ("desligado", 180, False, False)
        assert r[("shopee_nao_pago_lembrete", "b")] == ("desligado", 180, False, False)
        assert r[("shopee_nao_pago_lembrete", "c")] == ("desligado", 180, False, False)
        assert r[("tiktok_nao_pago_lembrete", "a")] == ("desligado", 180, False, False)
        assert r[("shopee_nao_pago", "a")] == ("enviar", 1200, True, True)

        f = await filas()

        def perto(chave, minutos):
            return abs(f[chave][1] - minutos) <= 1

        assert f["velho"][0] == "agendado" and perto("velho", 0) and f["velho"][2]
        assert perto("novo", 120) and f["novo"][2]
        assert perto("simular", 0) and perto("tiktok", 0)
        # Quem não muda: nem a hora, nem o `updated_at`.
        for chave, minutos in (
            ("cedo", 30),
            ("enviado", 600),
            ("sem-evento", 600),
            ("da-600", 600),
            ("lembrete", 120),
        ):
            assert perto(chave, minutos) and not f[chave][2], chave

        # De novo não muda mais nada (nenhuma regra em 1200), e o downgrade é vazio.
        antes = (await regras(), {k: v[:2] for k, v in (await filas()).items()})
        await _passo(db, mod, "upgrade")
        await _passo(db, mod, "downgrade")
        assert (await regras(), {k: v[:2] for k, v in (await filas()).items()}) == antes
    finally:
        mod.SCHEMA = "davinci"
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
