"""M-367 (03/12/2026): o robô da prioridade troca pelas regras por dia e horário (modo "ativo").

- desligado e observar: a rodada é a do main (as idas ao banco, o Bling, as trocas, os avisos);
- ativo: o EXEMPLO do dg054 e os três caminhos; só o pedido que entrou a partir de
  `prioridade_regras_desde`; o produto só com o 1º, como hoje; o saldo da rodada; a trava de 60
  minutos; a falha ao ler as regras (só o Flex troca); a hora de entrada guardada antes da troca; o
  Flex; o kit; 2 itens; ALTERAÇÕES (com o Incluir e o Tirar); o registro; voltar a chave.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import delete, event, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

import app.db as app_db
from app.config import Settings, get_settings
from app.models import (
    Alert,
    BlingOrder,
    FlexPedido,
    MargemAudit,
    PrioridadeRegraRegistro,
    ProdutoPrioridadeRegra,
    ProdutoRegra,
    UserRole,
)
from app.models.alert import ESCOPO_ADM
from app.models.pedido_situacao import PedidoAlteracao
from app.services import nf_auto_enfileirar
from app.services import pedido_alteracoes as alteracoes
from app.services import prioridade_estoque as prio
from app.services import prioridade_regras_robo as robo
from app.services.produto_prioridade_regras import Especifica, Regras
from tests.conftest import TEST_SCHEMA
from tests.test_nf_auto_enfileirar import _FakeRedis, _seed_loja
from tests.test_prioridade_flex import _contas_flex
from tests.test_prioridade_regras_robo_m360 import (
    DG054,
    MANHA,
    QUI,
    SAB,
    TARDE,
    _esvaziar,
    _pedidos_variados,
    cena,  # noqa: F401 — a fixture
    em,
)

pytestmark = pytest.mark.asyncio

NAO_LIDAS = "Regras de prioridade não lidas: nenhum pedido trocado pela prioridade."


@pytest_asyncio.fixture
async def ativo(cena, monkeypatch):  # noqa: F811
    """O EXEMPLO: ligado quinta, 03/12, às 08:00."""
    monkeypatch.setattr(get_settings(), "prioridade_regras_modo", "ativo")
    monkeypatch.setattr(get_settings(), "prioridade_regras_desde", "2026-12-03T08:00")
    return cena


def _puts(cena) -> list[tuple[int, list[str]]]:  # noqa: F811
    return [(c[1], [cod for cod, _q in c[2]]) for c in cena.bling.chamadas if c[0] == "PUT"]


def _tags(cena) -> dict[int, str]:  # noqa: F811
    """Onde cada pedido (de um item) está no Bling."""
    return {n: itens[0][0].rsplit(".", 1)[1] for n, itens in cena.bling.pedidos.items()}


async def _alteracoes(db: AsyncSession) -> list[tuple[str, str]]:
    db.expire_all()
    linhas = await db.execute(
        select(PedidoAlteracao.numero, PedidoAlteracao.texto).order_by(
            PedidoAlteracao.numero, PedidoAlteracao.id
        )
    )
    return list(linhas.tuples())


async def _avisos(db: AsyncSession) -> list[tuple[str, str]]:
    return list((await db.execute(select(Alert.title, Alert.escopo))).tuples())


async def _envelhecer_trocas(db: AsyncSession) -> None:
    await db.execute(update(MargemAudit).values(created_at=datetime.now(UTC) - timedelta(hours=2)))
    await db.commit()


# ================================================================ desligado e observar: o main


# O que a rodada de `_pedidos_variados` faz no main (a66d6fea): as idas ao banco (fora as do Flex),
# as chamadas ao Bling e as linhas de ALTERAÇÕES. O observar só acrescenta as idas do registro.
_LER_PRODUTO = ["SAVEPOINT", "SELECT produto_regras", "RELEASE"]
_GRAVAR_TROCA = [
    "SELECT margem_audit",
    "UPDATE bling_orders",
    "INSERT margem_audit",
    "SAVEPOINT",
    "SELECT products",
    "SELECT products",
    "INSERT pedido_alteracoes",
    "RELEASE",
]
BANCO = ["SELECT", *_LER_PRODUTO, "SELECT bling_orders", "SELECT products", *_GRAVAR_TROCA * 3]
BANCO_DO_REGISTRO = [
    "SELECT",
    *_LER_PRODUTO,
    "SELECT produto_prioridade_regras",
    "SELECT bling_orders",
    "SELECT prioridade_regras_registro",
    "SELECT products",
    "SELECT products",
    "INSERT prioridade_regras_registro",
]
BLING = [
    ("produto", "dg054.sp"),
    ("produto", "dg054.ci"),
    ("pedido", 312001),
    ("PUT", 312001, [("dg054.sp", 1)]),
    ("produto", "dg054.sp"),
    ("produto", "dg054.ci"),
    ("produto", "dg053.sp"),
    ("produto", "dg053.ci"),
    ("pedido", 312003),
    ("PUT", 312003, [("dg054.sp", 1), ("dg053.sp", 1)]),
    ("produto", "dg053.sp"),
    ("produto", "dg053.ci"),
    ("pedido", 312004),
    ("PUT", 312004, [("dg053.sp", 1)]),
    ("produto", "dg054.sp+a001.sp"),
    ("produto", "dg054.ci+a001.ci"),
]
LINHAS = [
    ("312001", "Prioridade .sp: dg054.ci → dg054.sp · Trocado pelo sistema"),
    ("312003", "Prioridade .sp: dg053.ci → dg053.sp · Trocado pelo sistema"),
    ("312004", "Prioridade .sp: dg053.ci → dg053.sp · Trocado pelo sistema"),
]


def _resumida(sql: str) -> str:
    """ "SELECT bling_orders" """
    tabela = re.search(rf'(?:FROM|INTO|UPDATE)\s+"?{TEST_SCHEMA}"?\.(\w+)', sql)
    return " ".join([sql.split()[0], *([tabela[1]] if tabela else [])])


@pytest.mark.parametrize("modo", ["desligado", "observar", "ativo"])  # o ativo, sem o desde
async def test_desligado_e_observar_sao_o_main(db, cena, monkeypatch, modo):  # noqa: F811
    monkeypatch.setattr(get_settings(), "prioridade_regras_modo", modo)
    await cena.produtos(dg054_sp=2, dg053_ci=5, dg053_sp=3, a001_ci=9, a001_sp=9)
    await cena.regras("dg053", Regras((".sp",)))
    await _pedidos_variados(db, cena)
    sqls: list[str] = []

    def anotar(_conn, _cursor, sql, *_):
        sqls.append(_resumida(sql))

    motor = app_db.engine.sync_engine
    event.listen(motor, "before_cursor_execute", anotar)
    try:
        resumo = await prio.prioridade_estoque_sweep()
    finally:
        event.remove(motor, "before_cursor_execute", anotar)
    registro = [] if modo == "desligado" else BANCO_DO_REGISTRO
    assert [s for s in sqls if " flex_" not in s] == BANCO + registro
    assert (resumo["trocados"], cena.bling.chamadas) == (3, BLING)
    assert cena.bling.extras == ([["a001.ci", "a001.sp"]] if registro else [])
    assert await _alteracoes(db) == LINHAS
    assert await _avisos(db) == []


async def test_produto_so_com_o_1o_e_letra_por_letra_como_hoje(db, cena, monkeypatch):  # noqa: F811
    """Sem 2º nem específica em nenhum: em ativo, as mesmas chamadas e as mesmas linhas."""
    monkeypatch.setattr(get_settings(), "prioridade_regras_desde", "2026-12-03T08:00")
    await db.execute(delete(ProdutoPrioridadeRegra))
    await db.commit()
    await cena.produtos(
        **{"dg054_sp": 2, "dg053_ci": 5, "dg053_sp": 3, "a001_ci": 9, "a001_sp": 9},
        **{"dg054_ci__a001_ci": 0, "dg054_sp__a001_sp": 0},
    )
    await cena.regras("dg053", Regras((".sp",)))
    fotos = []
    for modo in ("desligado", "ativo"):
        monkeypatch.setattr(get_settings(), "prioridade_regras_modo", modo)
        await _esvaziar(db, PedidoAlteracao)
        await _pedidos_variados(db, cena)
        resumo = await prio.prioridade_estoque_sweep()
        fotos.append((resumo, list(cena.bling.chamadas), await _alteracoes(db)))
    assert fotos[0] == fotos[1] and fotos[0][0]["trocados"] >= 3
    assert await cena.registro() == {}


# ================================================================ ativo: o exemplo


async def test_exemplo_do_dg054(db, ativo):
    await ativo.pedido(312001, [("dg054.ci", 1)], em(QUI, "07:50"))
    await ativo.pedido(312002, [("dg054.ci", 1)], em(QUI, "10:15"))
    await ativo.pedido(312003, [("dg054.ci", 1)], em(QUI, "14:20"))
    await ativo.pedido(312004, [("dg054.sp", 1)], em(QUI, "14:20"))
    await ativo.pedido(312005, [("dg054.ci", 1)], em(SAB, "10:00"))
    resumo = await prio.prioridade_estoque_sweep()
    assert resumo["trocados"] == 4 and resumo["falhas"] == 0
    onde = {312001: "sp", 312002: "sp", 312003: "ci", 312004: "ci", 312005: "sp"}
    assert _tags(ativo) == onde
    assert (await _alteracoes(db))[2] == (
        "312004",
        "Prioridade .ci: dg054.sp → dg054.ci · Trocado pelo sistema",
    )
    assert [n for n, _t in await _alteracoes(db)] == ["312001", "312002", "312004", "312005"]
    # O registro: onde a conta de hoje deixaria; a troca feita (a do 312001 é a de hoje).
    registro = {
        312001: ("sp", "sp", "—"),
        312002: ("sp", "sp", MANHA),
        312003: ("sp", "ci", TARDE),
        312004: ("sp", "ci", TARDE),
        312005: ("sp", "sp", "Geral 1º"),
    }
    assert await ativo.ficou() == registro
    assert (await ativo.registro())[312004, "dg054"].sku == "dg054.sp"
    # Na volta seguinte, nada muda.
    feitos = _puts(ativo)
    assert (await prio.prioridade_estoque_sweep())["trocados"] == 0
    assert _puts(ativo) == feitos and _tags(ativo) == onde
    assert await ativo.ficou() == registro
    # O espelho e o margem_audit, como hoje.
    db.expire_all()
    itens = await db.execute(select(BlingOrder.bling_id, BlingOrder.item_codigo))
    assert {n: cod.rsplit(".", 1)[1] for n, cod in itens} == onde
    audit = await db.execute(
        select(MargemAudit.valor_antigo, MargemAudit.valor_novo, MargemAudit.origem).where(
            MargemAudit.pedido_bling == "312004"
        )
    )
    assert list(audit.tuples()) == [("dg054.sp", "dg054.ci", "prioridade_estoque")]


async def test_exemplo_com_o_sp_em_zero_no_sabado(ativo):
    await ativo.produtos(dg054_sp=0)
    await ativo.pedido(312005, [("dg054.ci", 1)], em(SAB, "10:00"))
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312005: "ci"}
    assert await ativo.ficou() == {312005: ("ci", "ci", "Geral 2º")}


@pytest.mark.parametrize("caminho", ["rodada", "nf automática", "enfileirar"])
async def test_os_tres_caminhos(db, ativo, monkeypatch, client, auth_as, make_user, caminho):
    """A troca pelas regras e a hora de entrada guardada antes do PUT, que recria a linha."""
    admin = await make_user(role=UserRole.ADMIN)
    monkeypatch.setattr(nf_auto_enfileirar, "redis", _FakeRedis())
    await _seed_loja(db, admin, plataforma="shopee", bling_store_id="5001")
    await ativo.pedido(312004, [("dg054.sp", 1)], em(QUI, "14:20"))
    await db.execute(
        update(BlingOrder).values(
            numeroloja="2612030001",
            itemvalor=100,
            nome_destinatario="Cleso Menezes",
            cep_destino="30570050",
            endereco_destino="Rua Emídio Beruto",
            numero_destino="30",
            bairro_destino="Cinquentenário",
            cidade_destino="Belo Horizonte",
            uf_destino="MG",
        )
    )
    await db.commit()
    ativo.bling.creds.clear()
    put, no_put = ativo.bling.update_order, []

    async def update_order(bling_id, corpo):
        async with app_db.session_scope() as outra:
            r = PrioridadeRegraRegistro
            no_put.extend(await outra.execute(select(r.sku, r.entrada_em, r.tag_regras)))
        await put(bling_id, corpo)

    monkeypatch.setattr(ativo.bling, "update_order", update_order)
    if caminho == "rodada":
        await prio.prioridade_estoque_sweep()
    elif caminho == "nf automática":
        resumo = await nf_auto_enfileirar.run_auto_enfileirar_nf()
        assert resumo["enfileirados"] == 1, resumo
    else:
        auth_as(admin)
        r = await client.post(
            "/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["312004"]}
        )
        assert r.status_code == 200, r.text
    assert _puts(ativo) == [(312004, ["dg054.ci"])]
    assert await _alteracoes(db) == [
        ("312004", "Prioridade .ci: dg054.sp → dg054.ci · Trocado pelo sistema")
    ]
    assert no_put == [("dg054.sp", em(QUI, "14:20"), None)]  # a troca ainda não foi feita
    # A linha recriada depois não muda a hora.
    await db.execute(update(BlingOrder).values(created_at=em(QUI, "18:00").replace(day=5)))
    await db.commit()
    assert (await prio.prioridade_estoque_sweep())["trocados"] == 0


# ---------------------------------------------------------------- desde


async def test_antes_e_depois_do_desde(db, ativo):
    """As específicas mandariam os dois ao .ra; o de antes segue a conta de hoje até sair de Em
    aberto, mesmo com a linha recriada depois."""
    await ativo.produtos(dg053_ci=9, dg053_sp=9, dg053_ra=9)
    quinta = Especifica((3,), time(0), time(23, 59), ".ra")
    await ativo.regras("dg053", Regras((".sp",), (quinta,)))
    await ativo.pedido(312001, [("dg053.ci", 1)], em(QUI, "07:59:59"))
    await ativo.pedido(312002, [("dg053.ci", 1)], em(QUI, "08:00"))
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312001: "sp", 312002: "ra"}
    await db.execute(update(BlingOrder).values(created_at=em(QUI, "12:00")))
    await db.commit()
    await _envelhecer_trocas(db)
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312001: "sp", 312002: "ra"}


async def test_o_registro_do_pedido_de_antes_do_desde_e_a_troca_de_hoje(ativo):
    """Pelas regras os dois estariam no .ci; o de antes do desde foi (e fica) no .sp."""
    await ativo.pedido(312001, [("dg054.ci", 1)], em(QUI.replace(day=2), "14:20"))
    await ativo.pedido(312002, [("dg054.ci", 1)], em(QUI, "14:20"))
    for _volta in range(2):
        await prio.prioridade_estoque_sweep()
        assert _tags(ativo) == {312001: "sp", 312002: "ci"}
        assert await ativo.ficou() == {312001: ("sp", "sp", "—"), 312002: ("sp", "ci", TARDE)}


@pytest.mark.parametrize("modo", ["desligado", "observar", "ativo"])
async def test_incluir_e_tirar_entre_duas_voltas_nao_muda_a_hora_do_pedido(
    db, ativo, monkeypatch, modo
):
    """O pedido das 07:50, antes do desde, ganha às 14:20 um produto com regras e perde o dele."""
    monkeypatch.setattr(get_settings(), "prioridade_regras_modo", modo)
    await ativo.produtos(dg051_ci=9, dg051_sp=9)
    await ativo.pedido(312001, [("dg051.ci", 1)], em(QUI, "07:50"))
    await db.execute(update(BlingOrder).values(item_index=1))
    await db.commit()
    await ativo.pedido(312001, [("dg054.ci", 1)], em(QUI, "14:20"))
    await alteracoes._tirar_do_espelho(db, SimpleNamespace(bling_id=312001), "dg051.ci")
    await db.commit()
    (linha,) = (await db.execute(select(BlingOrder))).scalars()
    assert (linha.item_codigo, linha.item_index) == ("dg054.ci", 0)
    # Só em ativo a hora muda de dono: nas outras chaves, tudo como antes.
    assert linha.created_at == em(QUI, "07:50" if modo == "ativo" else "14:20")
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312001: "sp"}  # a conta de hoje


async def test_a_chave_o_desde_e_o_modo_do_get(client, auth_as, cena, make_user, monkeypatch):  # noqa: F811
    assert Settings.model_fields["prioridade_regras_modo"].default == "desligado"
    assert Settings.model_fields["prioridade_regras_desde"].default == ""
    auth_as(await make_user(role=UserRole.ADMIN))
    for chave, desde, modo in (
        ("ativo", "2026-12-07T08:00", "ativo"),
        (" Ativo ", " 2026-12-07 08:00 ", "ativo"),
        ("ativo", "", "observar"),
        ("ativo", "2026-12-07", "observar"),  # sem a hora valeria desde a meia-noite
        ("ativo", "07/12/2026 08:00", "observar"),
        ("ativo", "2026-12-07T08:00Z", "observar"),
        ("observar", "2026-12-07T08:00", "observar"),
        ("desligado", "2026-12-07T08:00", "desligado"),
        ("ativa", "2026-12-07T08:00", "desligado"),
    ):
        monkeypatch.setattr(get_settings(), "prioridade_regras_modo", chave)
        monkeypatch.setattr(get_settings(), "prioridade_regras_desde", desde)
        r = await client.get("/api/produto-regras/dg054.ci/prioridade-regras")
        assert (r.status_code, r.json()["modo"]) == (200, modo), (chave, desde)
    monkeypatch.setattr(get_settings(), "prioridade_regras_desde", "2026-12-07T08:00")
    assert get_settings().prioridade_regras_inicio == datetime(2026, 12, 7, 11, tzinfo=UTC)


# ---------------------------------------------------------------- o saldo e a trava


async def test_duas_vendas_para_uma_peca(ativo):
    """A do mais antigo; o segundo fica na tag em que está. Vale também da 2ª tag em diante."""
    await ativo.produtos(dg054_ci=1, dg054_sp=9)
    await ativo.pedido(312001, [("dg054.sp", 1)], em(QUI, "14:20"))
    await ativo.pedido(312002, [("dg054.sp", 1)], em(QUI, "14:20"))
    await ativo.produtos(dg053_ci=1, dg053_sp=0, dg053_ra=9)
    await ativo.regras("dg053", Regras((".sp", ".ci")))
    await ativo.pedido(312003, [("dg053.ra", 1)], em(QUI, "14:20"))
    await ativo.pedido(312004, [("dg053.ra", 1)], em(QUI, "14:20"))
    for _volta in range(2):
        await prio.prioridade_estoque_sweep()
        assert _tags(ativo) == {312001: "ci", 312002: "sp", 312003: "ci", 312004: "ra"}
    assert len(_puts(ativo)) == 2


async def test_a_peca_que_um_pedido_solta_serve_para_o_seguinte(ativo):
    """A única do .sp é do 312001, que as regras levam ao .ci; o da manhã a pega na mesma volta."""
    await ativo.produtos(dg054_ci=9, dg054_sp=1)
    await ativo.pedido(312001, [("dg054.sp", 1)], em(QUI, "14:20"))
    await ativo.pedido(312002, [("dg054.ci", 1)], em(QUI, "10:15"))
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312001: "ci", 312002: "sp"}


async def test_kits_que_dividem_o_fone(ativo):
    """Um fone no .ci para dois kits de modelos diferentes: só o mais antigo vai."""
    await ativo.produtos(
        **{f"dg05{n}_{t}__a001_{t}": 0 for n in (3, 4) for t in ("ci", "sp")},
        **{f"dg05{n}_{t}": 9 for n in (3, 4) for t in ("ci", "sp")},
        **{"a001_ci": 1, "a001_sp": 9},
    )
    await ativo.regras("dg053", DG054)
    await ativo.pedido(312001, [("dg054.sp+a001.sp", 1)], em(QUI, "14:20"))
    await ativo.pedido(312002, [("dg053.sp+a001.sp", 1)], em(QUI, "14:20"))
    await ativo.pedido(312003, [("dg054.sp+a001.ci", 1)], em(QUI, "14:20"))  # misturado
    await prio.prioridade_estoque_sweep()
    assert _puts(ativo) == []  # o misturado segura o único fone do .ci
    del ativo.bling.pedidos[312003]
    await prio.prioridade_estoque_sweep()
    assert _puts(ativo) == [(312001, ["dg054.ci+a001.ci"])]


async def _geral(db: AsyncSession, *tags: str) -> None:
    """O dg054 só com a regra geral."""
    await db.execute(delete(ProdutoPrioridadeRegra))
    await db.execute(update(ProdutoRegra).values(prioridade_estoque=tags[0]))
    db.add(ProdutoPrioridadeRegra(sku_base="dg054", tipo="geral", tags=list(tags[1:])))
    await db.commit()


async def test_trava_de_60_minutos_entre_as_tags_das_regras(db, ativo):
    await ativo.produtos(dg054_ra=9)
    await ativo.pedido(312004, [("dg054.sp", 1)], em(QUI, "14:20"))
    onde = []
    for tags in (("ci", "sp"), ("sp", "ci"), ("ra", "sp"), ("sp", "ra"), ("ci", "ra")):
        await _geral(db, *tags)
        resumo = await prio.prioridade_estoque_sweep()
        onde.append((_tags(ativo)[312004], resumo.get("anti_vai_e_volta", 0)))
    # Nem direto (.ci → .sp) nem por outra (.sp → .ci → .ra → .sp) ele volta antes dos 60 minutos.
    assert onde == [("ci", 0), ("ci", 1), ("ra", 0), ("ra", 1), ("ra", 1)]
    await _envelhecer_trocas(db)
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312004: "ci"}


async def test_sair_de_estoque_sem_a_peca_nao_espera_a_trava(db, ativo):
    await ativo.pedido(312004, [("dg054.sp", 1)], em(QUI, "14:20"))
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312004: "ci"}
    ativo.bling.fisico["dg054.ci"] = 0
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312004: "sp"}
    assert await ativo.ficou() == {312004: ("sp", "sp", "Geral 1º")}


# ---------------------------------------------------------------- as falhas


async def _flex(db: AsyncSession, cena, monkeypatch, numero: int) -> None:  # noqa: F811
    monkeypatch.setattr(get_settings(), "flex_pedido_no_sp", True)
    contas = await _contas_flex(db, cena.dono, monkeypatch)
    db.add(FlexPedido(bling_id=numero, plataforma="ml", integration_id=contas["sbc"]))
    await db.commit()


@pytest.mark.parametrize("coluna", ["produto_prioridade_regras.tags", "produto_regras.sku_base"])
async def test_sem_ler_as_regras_so_o_flex_troca(db, ativo, monkeypatch, coluna):
    """O banco recusa a leitura das regras, ou a do 1º de cada produto."""
    await _flex(db, ativo, monkeypatch, 312009)
    await ativo.pedido(312001, [("dg054.ci", 1)], em(QUI, "07:50"))
    await ativo.pedido(312003, [("dg054.ci", 1)], em(QUI, "14:20"))
    await ativo.pedido(312009, [("dg054.ci", 1)], em(QUI, "14:20"))
    tabela, nome = coluna.split(".")
    alter = f'ALTER TABLE "{TEST_SCHEMA}".{tabela} RENAME COLUMN'
    await db.execute(text(f"{alter} {nome} TO fora"))
    await db.commit()
    try:
        with capture_logs() as logs:
            for _volta in range(2):
                await prio.prioridade_estoque_sweep()
    finally:
        await db.execute(text(f"{alter} fora TO {nome}"))
        await db.commit()
    assert _tags(ativo) == {312001: "ci", 312003: "ci", 312009: "sp"}
    assert await _avisos(db) == [(NAO_LIDAS, ESCOPO_ADM)]  # um por hora
    assert [e["event"] for e in logs].count("prioridade_regras_nao_lidas") == 2
    assert await ativo.registro() == {}
    # Voltou a ler: a volta seguinte segue as regras.
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312001: "sp", 312003: "ci", 312009: "sp"}


async def test_sem_ler_as_regras_a_nf_segue(db, ativo, monkeypatch):
    """Só espera o pedido num estoque sem a peça: o check de estoque da NF o cancelaria."""

    async def _quebra(*_a):
        raise RuntimeError("regras fora do ar")

    monkeypatch.setattr(robo, "ler_regras", _quebra)
    await ativo.produtos(dg054_ci=1, dg054_sp=9)
    await ativo.pedido(312001, [("dg054.sp", 1), ("b025.12", 1)], em(QUI, "14:20"))
    await ativo.pedido(312002, [("dg054.ci", 2)], em(QUI, "14:20"))
    resumo = await prio.aplicar_prioridade_estoque(db, ["312001", "312002"])
    await db.commit()
    assert (resumo["trocados"], resumo["adiados"]) == (0, ["312002"])


async def test_sem_guardar_a_hora_o_pedido_fica_para_a_proxima_volta(db, ativo, monkeypatch):
    await ativo.produtos(dg053_ci=9, dg053_sp=9)
    await ativo.regras("dg053", Regras((".sp",)))
    await ativo.pedido(312003, [("dg053.ci", 1)], em(QUI, "14:20"))
    await ativo.pedido(312004, [("dg054.sp", 1)], em(QUI, "14:20"))
    gravar = robo._gravar

    async def _quebra(_linhas):
        raise RuntimeError("registro fora do ar")

    monkeypatch.setattr(robo, "_gravar", _quebra)
    resumo = await prio.prioridade_estoque_sweep()
    assert resumo["adiados"] == ["312004"]
    assert _tags(ativo) == {312003: "sp", 312004: "sp"}
    monkeypatch.setattr(robo, "_gravar", gravar)
    # Outra falha do registro não impede a troca.
    monkeypatch.setattr(robo, "observar", _quebra)
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312003: "sp", 312004: "ci"}


async def test_sem_ler_o_registro_so_o_pedido_com_regras_espera(db, ativo):
    """As regras foram lidas: o produto só com o 1º segue como hoje e o sino não toca."""
    await ativo.produtos(dg053_ci=9, dg053_sp=9)
    await ativo.regras("dg053", Regras((".sp",)))
    await ativo.pedido(312003, [("dg053.ci", 1)], em(QUI, "14:20"))
    await ativo.pedido(312004, [("dg054.sp", 1)], em(QUI, "14:20"))
    alter = f'ALTER TABLE "{TEST_SCHEMA}".prioridade_regras_registro RENAME COLUMN'
    await db.execute(text(f"{alter} sku TO fora"))
    await db.commit()
    try:
        with capture_logs() as logs:
            resumo = await prio.prioridade_estoque_sweep()
    finally:
        await db.execute(text(f"{alter} fora TO sku"))
        await db.commit()
    assert resumo["adiados"] == ["312004"]
    assert _tags(ativo) == {312003: "sp", 312004: "sp"}
    assert await _avisos(db) == []
    assert "prioridade_regras_entrada_nao_guardada" in [e["event"] for e in logs]
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312003: "sp", 312004: "ci"}


async def test_saldo_sem_resposta_fica_para_a_proxima_volta(ativo, monkeypatch):
    await ativo.pedido(312004, [("dg054.sp", 1)], em(QUI, "14:20"))

    async def _fora(_sku, estrito=False):
        raise TimeoutError

    with monkeypatch.context() as m:
        m.setattr(ativo.bling, "find_active_product_by_sku", _fora)
        assert (await prio.prioridade_estoque_sweep())["adiados"] == ["312004"]
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312004: "ci"}


@pytest.mark.parametrize("tabela", ["produto_prioridade_regras", "prioridade_regras_registro"])
async def test_sem_as_tabelas_no_banco_e_como_desligado(db, ativo, tabela):
    await ativo.pedido(312003, [("dg054.ci", 1)], em(QUI, "14:20"))
    await db.execute(text(f'ALTER TABLE "{TEST_SCHEMA}".{tabela} RENAME TO fora'))
    await db.commit()
    try:
        with capture_logs() as logs:
            await prio.prioridade_estoque_sweep()
    finally:
        await db.execute(text(f'ALTER TABLE "{TEST_SCHEMA}".fora RENAME TO {tabela}'))
        await db.commit()
    assert _tags(ativo) == {312003: "sp"} and await _avisos(db) == []
    assert not [e for e in logs if e["log_level"] in ("warning", "error")]


# ---------------------------------------------------------------- Flex, kit, 2 itens


async def test_o_flex_vem_antes_e_as_regras_nao_mexem_nele(db, ativo, monkeypatch):
    """Às 14:20 as regras mandam ao .ci; o pedido Flex vai ao .sp e leva a última peça de lá."""
    await ativo.produtos(dg054_sp=1)
    await _flex(db, ativo, monkeypatch, 312009)
    await ativo.pedido(312002, [("dg054.ci", 1)], em(QUI, "10:15"))
    await ativo.pedido(312009, [("dg054.ci", 1)], em(QUI, "14:20"))
    for _volta in range(2):
        await prio.prioridade_estoque_sweep()
        assert _tags(ativo) == {312002: "ci", 312009: "sp"}
        assert await ativo.ficou() == {312002: ("ci", "ci", "Geral 2º")}
    assert await _alteracoes(db) == []


async def test_kit_inteiro(db, ativo):
    await ativo.produtos(a001_ci=9, a001_sp=9, dg054_ci__a001_ci=0, dg054_sp__a001_sp=0)
    await ativo.pedido(312004, [("dg054.sp+a001.sp", 2)], em(QUI, "14:20"))
    await ativo.pedido(312005, [("dg054.sp+a001.ci", 1)], em(QUI, "14:20"))  # misturado
    resumo = await prio.prioridade_estoque_sweep()
    assert _puts(ativo) == [(312004, ["dg054.ci+a001.ci"])]
    assert resumo["sem_compensacao"] == 1 and resumo["estoque_movimentos"] == 0  # como hoje
    assert await _alteracoes(db) == [
        (
            "312004",
            "Prioridade .ci: dg054.sp+a001.sp → dg054.ci+a001.ci · Trocado pelo sistema",
        )
    ]


async def test_dois_itens_num_estoque_so(db, ativo, monkeypatch):
    """O a001 não tem regra nenhuma: vai junto ao .ci, sem linha, como hoje."""
    await ativo.produtos(a001_ci=9, a001_sp=9)
    await ativo.pedido(312004, [("dg054.sp", 1), ("a001.sp", 1)], em(QUI, "14:20"))
    corpos: list[dict] = []
    put = ativo.bling.update_order

    async def update_order(bling_id, corpo):
        corpos.append(corpo)
        await put(bling_id, corpo)

    monkeypatch.setattr(ativo.bling, "update_order", update_order)
    await prio.prioridade_estoque_sweep()
    assert _puts(ativo) == [(312004, ["dg054.ci", "a001.ci"])]
    assert (
        "SKU trocado pela prioridade de estoque (pedido todo no estoque CI): "
        "dg054.sp -> dg054.ci; a001.sp -> a001.ci"
    ) in corpos[0]["observacoes"]
    assert await _alteracoes(db) == [
        ("312004", "Prioridade .ci: dg054.sp → dg054.ci · Trocado pelo sistema")
    ]
    await prio.prioridade_estoque_sweep()
    assert len(_puts(ativo)) == 1


async def test_dois_itens_sem_estoque_para_os_dois(ativo):
    """Item a item: o produto só com o 1º segue o dele."""
    await ativo.produtos(dg053_ci=9, dg053_sp=9, dg054_sp=0, dg054_ci=9)
    await ativo.regras("dg053", Regras((".sp",)))
    await ativo.produtos(dg053_ci=0)
    await ativo.pedido(312004, [("dg054.sp", 1), ("dg053.ci", 1)], em(QUI, "14:20"))
    await prio.prioridade_estoque_sweep()
    assert _puts(ativo) == [(312004, ["dg054.ci", "dg053.sp"])]


# ---------------------------------------------------------------- ALTERAÇÕES e o registro


async def test_incluir_e_tirar_reconhecem_as_linhas_das_regras(db, ativo):
    await ativo.pedido(312004, [("dg054.sp", 1)], em(QUI, "14:20"))
    db.add(
        PedidoAlteracao(
            numero="312004",
            bling_id=312004,
            quando=datetime.now(UTC) - timedelta(minutes=30),
            usuario_nome="harry potter",
            tipo=alteracoes.TIPO_PRODUTO_INCLUIDO,
            texto="Produto incluído",
            sku_depois="dg054.sp",
            dados={},
        )
    )
    await db.commit()

    async def ja(tipo: str, sku: str) -> bool:
        return await alteracoes._ja_registrada(db, "312004", tipo, sku)

    incluido, removido = alteracoes.TIPO_PRODUTO_INCLUIDO, alteracoes.TIPO_PRODUTO_REMOVIDO
    assert await ja(incluido, "dg054.sp")
    await prio.prioridade_estoque_sweep()
    (linha,) = (
        await db.execute(select(PedidoAlteracao).where(PedidoAlteracao.usuario_nome == "Sistema"))
    ).scalars()
    assert alteracoes._troca_do_robo(linha) and linha.dados["quantidade"] == 1
    # O dg054.ci está explicado pelo robô; o dg054.sp, que ele tirou, voltou a não ter registro.
    assert await ja(incluido, "dg054.ci") and not await ja(incluido, "dg054.sp")
    assert not await ja(removido, "dg054.sp") and not await ja(removido, "dg054.ci")


async def test_a_troca_para_tag_sem_regra_nao_grava_linha(db, ativo, monkeypatch):
    """A irmã com saldo, como hoje."""
    monkeypatch.setattr(prio, "_redireciona", lambda cod: True)
    await ativo.produtos(dg054_ci=0, dg054_sp=0, dg054_ra=9)
    await ativo.pedido(312004, [("dg054.sp", 1)], em(QUI, "14:20"))
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312004: "ra"} and await _alteracoes(db) == []
    assert await ativo.ficou() == {312004: ("ra", "ra", "—")}


async def test_o_registro_guarda_a_troca_feita(ativo, monkeypatch):
    """O PUT recusado: o item ficou no .sp. A conta de hoje continua sendo só a conta."""
    await ativo.pedido(312004, [("dg054.sp", 1)], em(QUI, "14:20"))

    async def _recusa(_bling_id, _corpo):
        raise RuntimeError("erro 67")

    with monkeypatch.context() as m:
        m.setattr(ativo.bling, "update_order", _recusa)
        await prio.prioridade_estoque_sweep()
    assert await ativo.ficou() == {312004: ("sp", "sp", "—")}
    await prio.prioridade_estoque_sweep()
    assert await ativo.ficou() == {312004: ("sp", "ci", TARDE)}


async def test_o_registro_da_conta_de_hoje_desconta_o_que_ela_daria(ativo):
    """Uma peça no .sp para dois pedidos da tarde: hoje, só o mais antigo iria para lá."""
    await ativo.produtos(dg054_ci=9, dg054_sp=1)
    await ativo.pedido(312003, [("dg054.ci", 1)], em(QUI, "14:20"))
    await ativo.pedido(312004, [("dg054.ci", 1)], em(QUI, "14:20"))
    for _volta in range(2):
        await prio.prioridade_estoque_sweep()
        assert _puts(ativo) == []
        assert await ativo.ficou() == {312003: ("sp", "ci", TARDE), 312004: ("ci", "ci", TARDE)}


# O que a conta de hoje deixaria onde o pedido chegou, e as regras levam ao .ci: os saldos, as
# regras, os itens e o registro de cada número.
SO_ESPECIFICA = Regras((), (Especifica((3,), time(0), time(23, 59), ".ci"),))
PARTE_DA_CHEGADA = {
    "1º em 0": (
        {"dg054_sp": 0, "dg054_ra": 9},
        {},
        ["dg054.ra"],
        {"dg054": ("ra", "ci", TARDE)},
    ),
    "só a específica": (
        {"dg053_ci": 9, "dg053_sp": 9},
        {"dg053": SO_ESPECIFICA},
        ["dg053.sp"],
        {"dg053": ("sp", "ci", "Qui 00:00–23:59")},
    ),
    "dois itens, 1ºs diferentes": (
        {"dg053_ci": 99, "dg053_sp": 9},
        {"dg053": Regras((".ci", ".sp"))},
        ["dg054.sp", "dg053.sp"],
        {"dg054": ("sp", "ci", TARDE), "dg053": ("sp", "ci", "Geral 1º")},
    ),
    "com um item sem regra nenhuma": (
        {"dg053_ci": 99, "dg053_sp": 9, "dg051_ci": 99, "dg051_sp": 9},
        {"dg053": SO_ESPECIFICA},
        ["dg053.sp", "dg051.sp"],
        {"dg053": ("sp", "ci", "Qui 00:00–23:59")},
    ),
    "kit": (
        {f"{c}_{t}": 9 for c in ("dg054", "a001") for t in ("ci", "ra")}
        | {"dg054_sp": 0, "a001_sp": 9}
        | {f"dg054_{t}__a001_{t}": 0 for t in ("ci", "ra", "sp")},
        {},
        ["dg054.ra+a001.ra"],
        {"dg054+a001": ("ra", "ci", TARDE)},
    ),
}


@pytest.mark.parametrize("pela_nf", [False, True])
@pytest.mark.parametrize("caso", PARTE_DA_CHEGADA)
async def test_a_conta_de_hoje_parte_de_onde_o_pedido_chegou(db, ativo, caso, pela_nf):
    """Em todas as voltas, e também quando quem trocou foi a NF automática ou o Enfileirar."""
    saldos, regras, itens, registro = PARTE_DA_CHEGADA[caso]
    await ativo.produtos(**saldos)
    for base, r in regras.items():
        await ativo.regras(base, r)
    await ativo.pedido(312004, [(c, 1) for c in itens], em(QUI, "14:20"))
    if pela_nf:
        await prio.aplicar_prioridade_estoque(db, ["312004"])
        await db.commit()
    for _volta in range(3):
        await prio.prioridade_estoque_sweep()
        assert len(_puts(ativo)) == 1
        assert {
            base: (r.tag_hoje, r.tag_regras, r.regra)
            for (_n, base), r in (await ativo.registro()).items()
        } == registro


async def test_a_peca_que_o_seguinte_pegou_continua_dele_na_conta_de_hoje(ativo):
    """A última do .sp era do 312001; as regras o levaram ao .ci e o da manhã ficou com ela. Na
    conta de hoje, ele nunca a soltaria."""
    await ativo.produtos(dg054_ci=9, dg054_sp=1)
    await ativo.pedido(312001, [("dg054.sp", 1)], em(QUI, "14:20"))
    await prio.prioridade_estoque_sweep()
    await ativo.pedido(312002, [("dg054.ci", 1)], em(QUI, "10:15"))
    for _volta in range(3):
        await prio.prioridade_estoque_sweep()
        assert _tags(ativo) == {312001: "ci", 312002: "sp"}
        assert await ativo.ficou() == {312001: ("sp", "ci", TARDE), 312002: ("ci", "sp", MANHA)}


async def test_a_troca_feita_entra_no_registro_sem_a_conta_de_hoje(ativo):
    """O saldo do .sp, que só a conta de hoje olha, não veio."""
    await ativo.produtos(dg054_ra=9)
    await ativo.pedido(312004, [("dg054.ra", 1)], em(QUI, "14:20"))
    for fora, hoje in ((True, None), (False, "sp"), (True, "sp")):
        ativo.bling.saldos_fora = fora
        await prio.prioridade_estoque_sweep()
        assert _tags(ativo) == {312004: "ci"}
        assert await ativo.ficou() == {312004: (hoje, "ci", TARDE)}


async def test_a_conta_de_hoje_chega_a_todos(ativo, monkeypatch):
    """Sem caber todos os códigos a mais, o pedido sem ela é o primeiro da volta seguinte."""
    await ativo.produtos(dg054_ra=9, dg053_ci=9, dg053_sp=9, dg053_ra=9)
    await ativo.regras("dg053", DG054)
    await ativo.pedido(312001, [("dg054.ra", 1)], em(QUI, "14:20"))
    await ativo.pedido(312002, [("dg053.ra", 1)], em(QUI, "14:20"))
    for cabem, do_segundo in ((1, None), (2, "sp")):
        monkeypatch.setattr(robo, "_CODIGOS_MAX", cabem)
        await prio.prioridade_estoque_sweep()
        assert await ativo.ficou() == {
            312001: ("sp", "ci", TARDE),
            312002: (do_segundo, "ci", TARDE),
        }


@pytest.mark.parametrize("chave", ["desligado", "observar"])
async def test_voltar_a_chave(db, ativo, monkeypatch, chave):
    """Na volta seguinte, tudo pela conta de hoje (com a trava de 60 minutos dela)."""
    await ativo.pedido(312003, [("dg054.ci", 1)], em(QUI, "14:20"))
    await ativo.pedido(312004, [("dg054.sp", 1)], em(QUI, "14:20"))
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312003: "ci", 312004: "ci"}
    monkeypatch.setattr(get_settings(), "prioridade_regras_modo", chave)
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312003: "sp", 312004: "ci"}
    await _envelhecer_trocas(db)
    await prio.prioridade_estoque_sweep()
    assert _tags(ativo) == {312003: "sp", 312004: "sp"}
