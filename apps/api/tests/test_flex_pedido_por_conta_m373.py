# ruff: noqa: S608 — o schema rascunho da migration é o do teste (conftest), não do usuário.
"""M-373 (03/12/2026): com a tag por conta em "ativo", o pedido Flex vai pela tag da conta dele.

- Desligado e observar: as mesmas trocas, reservas, consultas, textos e telas, nem com contas em
  uso; em observar, só o log diz a tag que seria usada.
- Itens 2 a 9 do pedido e o EXEMPLO; pedido de antes e de depois; a conta que troca de tag; a chave
  que volta; a migration 0560, ida e volta, e o código novo sem ela.
Nenhuma chamada externa: o Bling de mentira reserva de verdade.
"""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, event, func, select, text, update
from structlog.testing import capture_logs

from app import redis_client
from app.config import get_settings
from app.models import (
    Alert,
    Base,
    BlingOrder,
    FlexLog,
    FlexPedido,
    Logistica,
    MargemAudit,
    NfFaturamento,
    StoreInfo,
    StoreInfoFlex,
    UserRole,
)
from app.services import (
    flex_config,
    flex_envio,
    flex_local,
    flex_motor,
    flex_tag_em_uso,
    flex_textos,
    marketplace_shipment_check,
    nf_emissao_gerar,
)
from app.services import prioridade_estoque as prio
from tests.test_flex_deteccao import _loja_ml_com_pedido_flex
from tests.test_flex_tag_ativo_m370 import _Redis
from tests.test_flex_tag_conta_m365 import SBC, Cenario, c  # noqa: F401 — c é a fixture
from tests.test_prioridade_flex import BlingComReserva

CIDADES = {".sp": SBC, ".cd": "Saltinho", ".pi": "Piracicaba", ".dv": "Diadema"}
ESTOQUE = {
    "dg054.ci": 5, "dg054.sp": 152, "dg010.ci": 5, "dg010.sp": 16, "dg010.pi": 24, "dg020.ci": 9,
    "dg020.sp": 4, "dg020.pi": 1, "dg030.ci": 9, "dg030.sp": 7, "a001.ci": 9, "a001.sp": 9,
    "a001.pi": 9, "b025.12": 84, "a019.cd": 7, "a019.sp": 3, "dg010.dv": 6,
}  # fmt: skip
CONTAS = {
    "atlas": (".sp", "ml", SBC), "poofy": (".cd", "ml", "SALTINHO - SP"),
    "pira": (".pi", "ml", "Piracicaba"), "lojasp": (".sp", "shopee", None),
    "lojapi": (".pi", "shopee", None), "lojacd": (".cd", "shopee", None),
    "lojadv": (".dv", "shopee", None), "sem": (None, "shopee", None),
}  # fmt: skip


class Mesa:
    """Os pedidos, o Bling e as duas rodadas: a que lê o envio e a da prioridade."""

    def __init__(self, c: Cenario, db, bling: BlingComReserva):  # noqa: F811
        self.c, self.db, self.bling = c, db, bling
        self.lidos: dict[str, flex_envio.EnvioLido] = {}

    async def vender(self, numero, conta, *itens, flex=True, chegou=None):
        """`itens`: o código, ou (código, quantidade)."""
        linhas = [i if isinstance(i, tuple) else (i, 1) for i in itens]
        for i, (codigo, qtd) in enumerate(linhas):
            x = BlingOrder(
                numero=numero, bling_id=int(numero), loja="1", item_index=i, item_codigo=codigo,
                item_quantidade=qtd, situacao="6", data=datetime.now(UTC),
            )  # fmt: skip
            if chegou:
                x.created_at = chegou
            self.db.add(x)
        await self.db.commit()
        self.bling.pedidos[numero] = linhas
        if flex:
            plataforma = CONTAS[conta][1]
            self.lidos[numero] = flex_envio.EnvioLido(
                int(numero), plataforma, self.c.iid[conta], numero, f"2000{numero}",
                "90022" if plataforma == "shopee" else "self_service", True,
            )  # fmt: skip

    async def ler(self, *numeros):
        """O shipment check: grava os pedidos Flex."""
        lidos = [e for n, e in self.lidos.items() if not numeros or n in numeros]
        await flex_envio.registrar_pedidos_flex(self.db, lidos)
        await self.db.commit()

    async def rodada(self, *numeros, ler=True) -> dict:
        if ler:
            await self.ler()
        resumo = await prio.aplicar_prioridade_estoque(self.db, list(numeros) or None)
        await self.db.commit()
        return resumo

    async def pedido(self, numero) -> tuple:
        self.db.expire_all()
        colunas = (FlexPedido.lote, FlexPedido.tag_da_conta, FlexPedido.no_sp, FlexPedido.alerta)
        q = select(*colunas).where(FlexPedido.bling_id == int(numero))
        return tuple((await self.db.execute(q)).one())

    async def saldo(self, sku, conta) -> int | None:
        """O saldo Flex do robô, como na rodada dele: pela tag em uso da conta."""
        local = await flex_local.carregar(forcar=True)
        tag = flex_local.da_conta(self.c.iid[conta])
        with flex_local.fixar(local):
            return (await flex_motor.calcular_saldos(self.db, [sku], tag))[sku].saldo


@pytest.fixture
async def mesa(c, db, monkeypatch):  # noqa: F811
    cfg = get_settings()
    for chave, valor in {
        "prioridade_substitui_item": True,
        "prioridade_pedido_estoque_unico": True,
        "estoque_familia_redireciona": False,
        "flex_pedido_no_sp": True,
        "flex_espera_envio_min": 0,
    }.items():
        monkeypatch.setattr(cfg, chave, valor)
    for sku, n in ESTOQUE.items():
        await c.produto(sku, n, "Mala" if sku[0] == "b" else "Celular")
    for nome, (tag, plataforma, origem) in CONTAS.items():
        await c.conta(nome, tag, plataforma, origem=origem)
    await db.commit()
    bling = BlingComReserva(ESTOQUE, {})

    async def cliente(_s):
        return bling

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", cliente)
    monkeypatch.setattr(redis_client, "redis", _Redis())
    _mapa(monkeypatch, {})
    flex_local.limpar_cache()
    yield Mesa(c, db, bling)
    flex_local.limpar_cache()


@pytest.fixture
async def tela(client, auth_as, make_user, db):
    admin = await make_user(role=UserRole.ADMIN)
    db.expunge(admin)
    auth_as(admin)
    return client


def _mapa(monkeypatch, mapa):
    async def ler(_s):
        return dict(mapa)

    monkeypatch.setattr(prio, "_mapa_prioridades", ler)


def _chave(mesa, valor):
    mesa.c.mp.setattr(get_settings(), "flex_tag_por_conta", valor)
    flex_local.limpar_cache()


async def _usar(mesa, conta, tag, *, entrou=None):
    """Põe a tag em uso na conta (None = tira), como a M-370; `entrou`: a linha da entrada."""
    loja = select(StoreInfo.id).where(StoreInfo.account_name == conta).scalar_subquery()
    await mesa.db.execute(
        update(StoreInfoFlex)
        .where(StoreInfoFlex.store_info_id == loja)
        .values(tag_em_uso=tag, cidade_em_uso=CIDADES.get(tag), em_uso_desde=func.now())
    )
    if entrou:
        loja_id = (await mesa.db.execute(select(loja))).scalar_one()
        mesa.db.add(
            FlexLog(
                integration_id=mesa.c.iid[conta], plataforma=CONTAS[conta][1], acao="aprovar",
                resultado="ok", sku=str(loja_id), motivo=f"tag em uso: {tag}; antes: None",
                modo="ativo", criado_em=entrou,
            )  # fmt: skip
        )
    await mesa.db.commit()


async def _ativar(mesa):
    """Todas em uso na tag delas, menos a sem tag."""
    for conta, (tag, *_) in CONTAS.items():
        if tag:
            await _usar(mesa, conta, tag)
    _chave(mesa, "ativo")


async def _avisos(db) -> list[tuple[str, str]]:
    await db.rollback()
    return [(a.title, a.message) for a in (await db.execute(select(Alert))).scalars()]


# ---- Desligado e observar ----------------------------------------------------------------------


async def _foto(mesa, tela) -> dict:
    """Pedidos Flex de todo jeito, duas voltas, os saldos e as telas. Deixa tudo como estava."""
    db, sql, fisico = mesa.db, [], dict(mesa.bling.fisico)

    def anotar(_conexao, _cursor, comando, *_):
        sql.append(comando)

    banco = db.get_bind()
    event.listen(banco, "before_cursor_execute", anotar)
    try:
        for numero, conta, *itens in [
            ("1001", "atlas", "dg054.ci"), ("1002", "lojapi", "dg010.ci", "a001.ci"),
            ("1003", "poofy", "b025.12"), ("1004", "lojacd", "b025.12"),
            ("1005", "lojapi", "dg020.pi", ("dg030.ci", 8)), ("1006", "pira", "dg010.sp"),
            ("1007", "sem", "dg020.ci"), ("1008", "lojadv", "a019.cd"),
        ]:  # fmt: skip
            await mesa.vender(numero, conta, *itens)
        await mesa.vender("1009", "lojapi", ("dg030.ci", 2), flex=False)
        resumos = [await mesa.rodada()]
        mesa.bling.fisico["dg030.sp"] = 20
        saiu = update(BlingOrder).where(BlingOrder.numero.in_(["1003", "1008"]))
        await db.execute(saiu.values(situacao="9"))
        await db.commit()
        resumos += [await mesa.rodada(), await mesa.rodada("1009", ler=False)]
        saldos = [await mesa.saldo(s, "lojapi") for s in ("dg010.sp", "dg030.sp", "a019.sp")]
    finally:
        event.remove(banco, "before_cursor_execute", anotar)
    telas = {}
    for rota in ("acesso", "config", "pedidos"):
        r = await tela.get(f"/api/flex/{rota}")
        assert r.status_code == 200, r.text
        telas[rota] = r.json()
    telas["pedidos"].sort(key=lambda p: p["bling_id"])
    for p in telas["pedidos"]:
        p.pop("detectado_em")
    colunas = [x for x in FlexPedido.__table__.c if x.name != "tag_da_conta"]
    ignora = {"detectado_em", "atualizado_em", "sp_em"}
    linhas = await db.execute(select(*colunas).order_by(FlexPedido.bling_id))
    foto = {
        "puts": mesa.bling.puts[:],
        "obs": dict(mesa.bling.observacoes),
        "pedidos": [
            {k: str(v) for k, v in x.items() if k not in ignora} for x in linhas.mappings()
        ],
        "avisos": sorted(await _avisos(db)),
        "resumos": resumos,
        "saldos": saldos,
        "telas": telas,
        "sql": sql,
    }
    for modelo in (FlexPedido, FlexLog, Alert, BlingOrder, MargemAudit):
        await db.execute(delete(modelo))
    await db.commit()
    mesa.bling.fisico, mesa.bling.pedidos = fisico, {}
    mesa.bling.puts.clear()
    mesa.bling.observacoes.clear()
    mesa.lidos.clear()
    return foto


async def test_desligado_e_observar_iguais(mesa, tela, db):
    """Mesmo com contas em uso e a constante em True. (A foto da base é a mesma: comparada na
    entrega.)"""
    assert flex_config.FLEX_PEDIDO_POR_CONTA is True
    _chave(mesa, "desligado")
    await _foto(mesa, tela)  # o que só a 1ª volta do processo lê
    _chave(mesa, "desligado")
    hoje = await _foto(mesa, tela)
    for conta, (tag, *_) in CONTAS.items():
        if tag:
            await _usar(mesa, conta, tag)
    for valor in ("desligado", "observar", "qualquer"):
        _chave(mesa, valor)
        assert await _foto(mesa, tela) == hoje, valor
    assert dict(hoje["puts"])["1002"] == ["dg010.sp", "a001.sp"]
    assert {p["lote"] for p in hoje["pedidos"]} == {"sp"}
    assert len(hoje["avisos"]) >= 2 and all("no .sp" in t for t, _ in hoje["avisos"])
    for nome in ("tag_da_conta", "store_info_flex", "produto_tag_cidades", "pg_constraint"):
        assert not [x for x in hoje["sql"] if nome in x], nome
    assert not {"cidade", "lote"} & hoje["telas"]["config"].keys()
    assert not any({"tag", "cidade"} & x.keys() for x in hoje["telas"]["config"]["contas"])
    assert not any("cidade" in p for p in hoje["telas"]["pedidos"])


async def test_observar_diz_no_log_a_tag(mesa):
    mesa.c.mp.setattr(prio.flex_pedido_tag, "previstas", {})
    contas = list((await mesa.c.calcular()).values())
    await mesa.vender("1001", "lojapi", "dg010.sp")
    await mesa.vender("1002", "poofy", "b025.12")
    await mesa.vender("1003", "sem", "dg010.sp")
    _chave(mesa, "observar")
    prio.flex_pedido_tag.prever(contas)
    with capture_logs() as logs:
        await mesa.rodada()
    vistos = [x for x in logs if x["event"] == "prioridade_estoque_flex_tag_prevista"]
    assert [x["pedidos"] for x in vistos] == [{"1001": ".pi", "1002": ".cd"}]
    assert mesa.bling.puts == []
    # Em "ativo" a tag está gravada no pedido, e o log não repete.
    await _ativar(mesa)
    await flex_local.carregar()
    prio.flex_pedido_tag.prever(contas)
    assert prio.flex_pedido_tag.previstas == {}


# ---- O EXEMPLO, e os itens 2, 3 e 5 ------------------------------------------------------------


async def test_exemplo(mesa, db):
    await _ativar(mesa)
    await mesa.vender("1001", "lojasp", "dg054.ci")
    await mesa.vender("1002", "poofy", "b025.12")
    await mesa.vender("1003", "lojapi", "dg010.sp")
    await mesa.vender("1004", "pira", "dg010.sp+a001.sp", ("dg010.ci", 2))
    await mesa.rodada()
    assert dict(mesa.bling.puts) == {
        "1001": ["dg054.sp"], "1003": ["dg010.pi"], "1004": ["dg010.pi+a001.pi", "dg010.pi"]
    }  # fmt: skip
    assert await mesa.pedido("1001") == ("sp", True, True, None)
    assert await mesa.pedido("1002") == ("cd", True, True, None)
    assert await mesa.pedido("1003") == ("pi", True, True, None)
    assert "estoque PI (pedido Flex): dg010.sp -> dg010.pi" in mesa.bling.observacoes["1003"]
    assert not await _avisos(db)
    # Sem vai e vem: nas voltas seguintes, nada.
    for _ in range(2):
        await mesa.rodada()
    assert len(mesa.bling.puts) == 3


async def test_ml_que_nao_sai_da_cidade_da_tag(mesa, db):
    """O pedido segue como um normal: nem a tag da conta, nem o local de saída."""
    await _ativar(mesa)
    await db.execute(text(f"UPDATE {_tabela('flex_conta')} SET origem_cidade = '{SBC}'"))
    await db.commit()
    await mesa.vender("1001", "pira", "dg010.ci")
    await mesa.vender("1002", "lojapi", "dg010.ci")  # Shopee: sem cidade
    resumo = await mesa.rodada()
    assert resumo["flex_outro_local"] == ["1001"]
    assert mesa.bling.puts == [("1002", ["dg010.pi"])]
    assert await mesa.pedido("1001") == ("sp", False, False, None)
    # A cidade passou a bater: o pedido vai para a tag da conta, e dali não sai mais.
    for cidade in ("Piracicaba", SBC):
        await db.execute(text(f"UPDATE {_tabela('flex_conta')} SET origem_cidade = '{cidade}'"))
        await db.commit()
        await mesa.rodada()
        assert mesa.bling.puts[1:] == [("1001", ["dg010.pi"])]
        assert await mesa.pedido("1001") == ("pi", True, True, None)


async def test_a_tag_muda_antes_do_endereco_no_ml(mesa, db):
    """O pedido que chega no meio da troca da conta vai para a tag nova quando a cidade bate."""
    await _ativar(mesa)
    await _usar(mesa, "atlas", ".pi")
    await mesa.vender("1001", "atlas", "dg010.ci")
    await mesa.rodada()
    assert mesa.bling.puts == []
    await db.execute(text(f"UPDATE {_tabela('flex_conta')} SET origem_cidade = 'Piracicaba'"))
    await db.commit()
    await mesa.rodada()
    assert mesa.bling.puts == [("1001", ["dg010.pi"])]


@pytest.mark.parametrize("valor", ["ativo", "observar"])
async def test_conta_fora_da_lista_do_flex(mesa, monkeypatch, valor):
    """Tirou a conta da lista: o robô para de trocar e de segurar peça para o pedido dela."""
    await _ativar(mesa)
    await mesa.vender("1001", "lojapi", ("dg020.ci", 2))  # dg020.pi: 1
    await mesa.rodada()
    assert "O .pi não cobre" in (await mesa.pedido("1001"))[3]
    _chave(mesa, valor)
    monkeypatch.setattr(get_settings(), "flex_contas", str(mesa.c.iid["atlas"]))
    mesa.bling.fisico["dg020.pi"] = 2
    _mapa(monkeypatch, {"dg020": "pi"})
    await mesa.vender("1002", "lojasp", "dg020.ci", flex=False)
    await mesa.rodada("1002")
    assert mesa.bling.puts == [("1002", ["dg020.pi"])]
    _mapa(monkeypatch, {})
    mesa.bling.fisico["dg020.pi"] = 9
    resumo = await mesa.rodada()
    assert resumo["flex_outro_local"] == ["1001"] and len(mesa.bling.puts) == 1


async def test_conta_sem_tag_em_uso_segue_a_regra_de_hoje(mesa):
    await _ativar(mesa)
    await mesa.vender("1001", "sem", "dg020.ci")
    await mesa.vender("1002", "sem", ("dg030.ci", 8))  # o .sp só tem 7
    await _usar(mesa, "pira", None)
    await mesa.vender("1003", "pira", "dg010.ci")  # não sai do local: normal, como hoje
    await mesa.rodada()
    assert mesa.bling.puts == [("1001", ["dg020.sp"])]
    lote, da_conta, no_sp, alerta = await mesa.pedido("1002")
    assert (lote, da_conta, no_sp) == ("sp", None, False) and "O .sp não cobre" in alerta
    assert await mesa.pedido("1003") == ("sp", None, False, None)


async def test_dois_itens_com_falta_em_um_nao_troca_nenhum(mesa, db):
    await _ativar(mesa)
    await mesa.vender("1001", "lojapi", "dg010.ci", ("dg020.ci", 2))  # dg020.pi: 1
    await mesa.rodada()
    assert mesa.bling.puts == []
    _lote, _da_conta, _no_sp, alerta = await mesa.pedido("1001")
    assert alerta == (
        "O .pi não cobre este pedido Flex e ele NÃO foi trocado de lote: "
        "dg020.ci: o dg020.pi tem 1 livre e o pedido precisa de 2"
    )
    [(titulo, mensagem)] = await _avisos(db)
    assert titulo == "Pedido Flex 1001 sem peça no .pi"
    assert "Piracicaba" in mensagem and SBC not in mensagem and ".sp" not in mensagem
    # Chegou: vai inteiro, e o aviso sai.
    mesa.bling.fisico["dg020.pi"] = 2
    await mesa.rodada()
    assert mesa.bling.puts == [("1001", ["dg010.pi", "dg020.pi"])]
    assert (await mesa.pedido("1001"))[3] is None


async def test_a_mesma_peca_nao_vai_para_dois_pedidos(mesa, monkeypatch):
    """E a peça que falta a um pedido Flex fica segurada, na tag dele, contra os normais."""
    await _ativar(mesa)
    await mesa.vender("1001", "lojapi", "dg020.ci")
    await mesa.vender("1002", "pira", "dg020.sp")
    await mesa.rodada()
    assert mesa.bling.puts == [("1001", ["dg020.pi"])]
    assert "dg020.pi tem 0 livre" in (await mesa.pedido("1002"))[3]
    _mapa(monkeypatch, {"dg020": "pi"})
    mesa.bling.fisico["dg020.pi"] = 2
    await mesa.vender("1000", "lojasp", "dg020.ci", flex=False)  # o mais antigo
    await mesa.rodada("1000", ler=False)  # só o normal na volta: a reserva vem do banco
    assert len(mesa.bling.puts) == 1
    await mesa.rodada()
    assert mesa.bling.puts[1:] == [("1002", ["dg020.pi"])]
    mesa.bling.fisico["dg020.pi"] = 3
    await mesa.rodada()
    assert mesa.bling.puts[2:] == [("1000", ["dg020.pi"])]


# ---- Item 4: a tag gravada não muda ------------------------------------------------------------


async def test_pedido_de_antes_e_de_depois_de_a_conta_entrar(mesa):
    agora = datetime.now(UTC)
    _chave(mesa, "desligado")
    await mesa.vender("1001", "lojapi", "dg010.ci")
    await mesa.ler()  # já gravado, com o local
    await _ativar(mesa)
    await _usar(mesa, "lojapi", ".pi", entrou=agora)
    await mesa.vender("1002", "lojapi", "dg010.ci", chegou=agora - timedelta(minutes=1))
    await mesa.vender("1003", "lojapi", "dg010.ci", chegou=agora + timedelta(minutes=1))
    await mesa.rodada()
    assert mesa.bling.puts == [
        ("1001", ["dg010.sp"]), ("1002", ["dg010.sp"]), ("1003", ["dg010.pi"])
    ]  # fmt: skip
    assert [(await mesa.pedido(n))[:2] for n in ("1001", "1002", "1003")] == [
        ("sp", None), ("sp", None), ("pi", True)
    ]  # fmt: skip
    for _ in range(2):
        await mesa.rodada()
    assert len(mesa.bling.puts) == 3


@pytest.mark.parametrize("depois", [".sp", ".cd", None])
async def test_a_conta_troca_de_tag_e_o_pedido_fica(mesa, depois):
    await _ativar(mesa)
    await mesa.vender("1001", "lojapi", ("dg010.ci", 30))
    await mesa.rodada()
    await _usar(mesa, "lojapi", depois)
    await mesa.rodada()
    assert mesa.bling.puts == [] and (await mesa.pedido("1001"))[:2] == ("pi", True)
    assert "O .pi não cobre" in (await mesa.pedido("1001"))[3]
    mesa.bling.fisico["dg010.pi"] = 30
    await mesa.vender("1002", "lojapi", "dg020.ci")
    await mesa.rodada()
    assert ("1001", ["dg010.pi"]) in mesa.bling.puts
    assert (await mesa.pedido("1002"))[:2] == (depois.lstrip("."), True) if depois else ("sp", None)


async def test_a_chave_volta_e_o_pedido_gravado_fica_ate_sair(mesa, db):
    await _ativar(mesa)
    await mesa.vender("1001", "lojapi", ("dg010.ci", 30))
    await mesa.vender("1002", "poofy", "b025.12")
    await mesa.vender("1003", "lojapi", "dg020.ci")
    await mesa.rodada()
    for valor in ("observar", "desligado"):
        _chave(mesa, valor)
        resumo = await mesa.rodada()
        assert resumo["trocados"] == 0 and "flex_outro_local" not in resumo, valor
        assert [(await mesa.pedido(n))[:2] for n in ("1001", "1002", "1003")] == [
            ("pi", True), ("cd", True), ("pi", True)
        ]  # fmt: skip
    mesa.bling.fisico["dg010.pi"] = 30
    await mesa.vender("1004", "lojapi", "dg020.ci")  # o novo, pelo local
    await mesa.rodada()
    assert mesa.bling.puts[1:] == [("1001", ["dg010.pi"]), ("1004", ["dg020.sp"])]
    assert (await mesa.pedido("1004"))[:2] == ("sp", None)
    # Saiu: fica com a tag, como qualquer um.
    await db.execute(update(BlingOrder).values(situacao="15"))
    await db.commit()
    await mesa.ler()
    assert (await mesa.pedido("1001"))[0] == "pi"


# ---- Item 6: .cd, .dv e kits -------------------------------------------------------------------


async def test_destino_cd(mesa, db):
    """Sem tag que já é o produto não troca nem avisa; o resto precisa de produto no .cd."""
    await _ativar(mesa)
    await mesa.vender("1001", "lojacd", "b025.12")
    await mesa.vender("1002", "lojacd", "a019.sp")
    await mesa.vender("1003", "lojacd", "b025.12", "dg010.sp")  # dg010.cd não existe
    await mesa.vender("1004", "lojacd", "b025.12", "a019.cd")
    await mesa.vender("1005", "lojacd", "b025.12", ("a019.sp", 8))  # o a019.cd só tem 7
    await mesa.rodada()
    assert mesa.bling.puts == [("1002", ["a019.cd"])]
    assert "dg010.cd" in (await mesa.pedido("1003"))[3]
    assert [(await mesa.pedido(n))[2:] for n in ("1001", "1002", "1004")] == [(True, None)] * 3
    assert "a019.cd tem 5 livre" in (await mesa.pedido("1005"))[3]
    assert {t for t, _ in await _avisos(db)} == {
        "Pedido Flex 1003 sem peça no .cd", "Pedido Flex 1005 sem peça no .cd"
    }  # fmt: skip


async def test_destino_dv_e_kits(mesa):
    await _ativar(mesa)
    await mesa.vender("1001", "lojadv", "dg010.sp")
    await mesa.vender("1002", "lojadv", "dg020.sp")  # sem produto no .dv
    await mesa.vender("1003", "lojadv", "b025.12")  # sem tag só é o produto no .cd
    await mesa.vender("1004", "lojadv", "dg010.sp+a001.sp")  # o kit .dv não está cadastrado
    await mesa.vender("1005", "lojadv", "dg010.sp+a001.ci")  # tags misturadas
    await mesa.rodada()
    assert mesa.bling.puts == [("1001", ["dg010.dv"])]
    for numero in ("1002", "1003", "1004", "1005"):
        assert "O .dv não cobre" in (await mesa.pedido(numero))[3], numero
    # Com o kit cadastrado, vai.
    mesa.bling.fisico["a001.dv"] = 5
    await mesa.rodada()
    assert mesa.bling.puts[1:] == [("1004", ["dg010.dv+a001.dv"])]


async def test_cd_us_e_dv_fora_do_pedido_flex_da_conta(mesa, monkeypatch):
    """Pedido normal, e Flex de conta em outra tag: .cd e .us não saem nem chegam."""
    await _ativar(mesa)
    mesa.bling.fisico |= {"a019.us": 3, "a019.ci": 3}
    _mapa(monkeypatch, {"a019": "sp", "dg010": "sp"})
    await mesa.vender("1001", "lojacd", "a019.sp", flex=False)
    await mesa.vender("1002", "lojacd", "a019.cd", flex=False)
    await mesa.vender("1003", "lojacd", "a019.us", flex=False)
    await mesa.vender("1004", "lojasp", "a019.cd")
    await mesa.vender("1005", "lojasp", "a019.us")
    await mesa.rodada()
    assert mesa.bling.puts == []
    assert ".cd não tem .sp equivalente" in (await mesa.pedido("1004"))[3]


async def test_sem_os_codigos_do_cd_o_pedido_espera(mesa, monkeypatch):
    """Sem a lista das malas, todas pareceriam fora da tag: a volta seguinte decide."""
    await _ativar(mesa)
    await mesa.vender("1001", "poofy", "b025.12")
    await mesa.vender("1002", "lojapi", "dg010.sp")
    await mesa.ler()

    async def nenhum(lote, kits=None):
        return (frozenset(), frozenset()), False

    monkeypatch.setattr(flex_tag_em_uso, "_ler_codigos_sem_tag", nenhum)
    resumo = await mesa.rodada(ler=False)
    assert resumo["adiados"] == ["1001"] and resumo["consulta_falhou"] == 1
    assert mesa.bling.puts == [("1002", ["dg010.pi"])]
    assert (await mesa.pedido("1001"))[3] is None


# ---- Item 7: o que continua --------------------------------------------------------------------


async def test_a_chave_do_pedido_no_sp_desligada(mesa, monkeypatch):
    await _ativar(mesa)
    monkeypatch.setattr(get_settings(), "flex_pedido_no_sp", False)
    await mesa.vender("1001", "lojapi", "dg010.sp")
    await mesa.vender("1002", "lojacd", "a019.sp")
    await mesa.rodada()
    assert mesa.bling.puts == [] and (await mesa.pedido("1001")) == ("pi", True, False, None)


async def test_ja_na_fila_da_nf_nao_troca_e_avisa(mesa, db):
    await _ativar(mesa)
    await mesa.vender("1001", "lojapi", "dg010.sp")
    await mesa.vender("1002", "poofy", "b025.12")  # já está na tag: nada a dizer
    for numero in mesa.lidos:
        db.add(NfFaturamento(pedido_bling=numero, status_faturamento="processando"))
    await db.commit()
    resumo = await mesa.rodada()
    assert mesa.bling.puts == [] and resumo["flex_na_fila_da_nf"] == 1
    alerta = (await mesa.pedido("1001"))[3]
    assert "fila da NF" in alerta and ".pi à mão" in alerta and ".sp" not in alerta.split("—")[-1]
    assert (await mesa.pedido("1002"))[3] is None


async def test_espera_o_tipo_de_envio(mesa, monkeypatch, db):
    """Antes de o envio ser lido, o pedido da conta não é trocado como um normal."""
    await _ativar(mesa)
    monkeypatch.setattr(get_settings(), "flex_espera_envio_min", 10)
    _mapa(monkeypatch, {"dg010": "sp"})
    loja = update(StoreInfo).where(StoreInfo.account_name == "lojapi")
    await db.execute(loja.values(bling_store_id="1"))
    await mesa.vender("1001", "lojapi", "dg010.ci")
    resumo = await mesa.rodada(ler=False)
    assert resumo["adiados_envio"] == ["1001"] and mesa.bling.puts == []
    await mesa.rodada()
    assert mesa.bling.puts == [("1001", ["dg010.pi"])]


async def test_tags_ainda_nao_lidas_nao_gravam_o_pedido(mesa, monkeypatch):
    """Logo depois de subir, sem ler as tags: gravar prenderia o pedido ao local de saída."""
    await _ativar(mesa)
    ler = flex_tag_em_uso._em_uso

    async def cai(*a):
        raise RuntimeError("a conexão caiu")

    monkeypatch.setattr(flex_tag_em_uso, "_em_uso", cai)
    await mesa.vender("1001", "lojapi", "dg010.ci")
    with pytest.raises(RuntimeError, match="não foram lidas"):
        await mesa.ler()
    await mesa.db.rollback()
    assert (await mesa.db.execute(select(func.count(FlexPedido.bling_id)))).scalar_one() == 0
    monkeypatch.setattr(flex_tag_em_uso, "_em_uso", ler)
    await mesa.rodada()
    assert mesa.bling.puts == [("1001", ["dg010.pi"])]


@pytest.mark.parametrize("valor", ["ativo", "desligado"])
async def test_falha_ao_gravar_segura_o_prazo(db, monkeypatch, valor):
    """Com prazo e sem `flex_pedido`, o pedido Flex seria trocado como um normal. Só em "ativo"."""
    await _loja_ml_com_pedido_flex(db, monkeypatch)
    monkeypatch.setattr(get_settings(), "flex_tag_por_conta", valor)
    flex_local.limpar_cache()
    ler, gravar = flex_tag_em_uso._em_uso, flex_envio._no_sp_por_pedido

    async def cai(*a):
        raise RuntimeError("a conexão caiu")

    async def gravados():
        await db.rollback()
        prazo = (await db.execute(select(BlingOrder.marketplace_ship_deadline))).scalar_one()
        tipo = (await db.execute(select(Logistica.envio_flex))).scalar_one()
        pedidos = (await db.execute(select(func.count(FlexPedido.bling_id)))).scalar_one()
        return prazo is not None, tipo, pedidos

    try:
        monkeypatch.setattr(flex_tag_em_uso, "_em_uso", cai)
        monkeypatch.setattr(flex_envio, "_no_sp_por_pedido", cai if valor != "ativo" else gravar)
        await marketplace_shipment_check.run_check_marketplace_shipped_orders()
        assert await gravados() == ((False, None, 0) if valor == "ativo" else (True, True, 0))
        monkeypatch.setattr(flex_tag_em_uso, "_em_uso", ler)
        monkeypatch.setattr(flex_envio, "_no_sp_por_pedido", gravar)
        await marketplace_shipment_check.run_check_marketplace_shipped_orders()
        assert await gravados() == (True, True, 1)
    finally:
        flex_local.limpar_cache()


# ---- Saldos, "acertado" e telas ----------------------------------------------------------------


async def test_saldos_e_acertado_pela_tag_gravada(mesa, tela, db):
    await _ativar(mesa)
    await mesa.vender("1001", "lojapi", ("dg010.ci", 4))
    await mesa.vender("1002", "lojasp", ("dg010.ci", 3))
    await mesa.vender("1003", "lojacd", ("b025.12", 2))
    await mesa.vender("1004", "lojacd", "dg010.sp")
    await mesa.ler()
    # Em aberto e fora da tag: cada um tira a peça da sua.
    assert await mesa.saldo("dg010.pi", "lojapi") == 24 - 4
    assert await mesa.saldo("dg010.sp", "lojasp") == 16 - 3
    assert await mesa.saldo("b025.12", "lojacd") == 84  # já na tag: o Bling reserva
    # Saíram sem passar pela tag: esperam o acerto nela.
    await db.execute(update(BlingOrder).values(situacao="9"))
    await db.commit()
    assert await mesa.saldo("dg010.pi", "lojapi") == 24 - 4
    r = await tela.get("/api/flex/pedidos")
    vistos = {p["bling_id"]: (p["lote"], p["cidade"], p["acerto_pendente"]) for p in r.json()}
    assert vistos == {
        1001: ("pi", "Piracicaba", True), 1002: ("sp", SBC, True),
        1003: ("cd", "Saltinho", False), 1004: ("cd", "Saltinho", True),
    }  # fmt: skip
    assert (await tela.post("/api/flex/pedidos/1003/acertado")).status_code == 409
    assert (await tela.post("/api/flex/pedidos/1001/acertado")).status_code == 200
    db.expire_all()
    assert await mesa.saldo("dg010.pi", "lojapi") == 24


async def test_textos_com_a_tag_e_a_cidade_da_conta(mesa, tela, db):
    await _ativar(mesa)
    await flex_local.carregar()
    config = (await tela.get("/api/flex/config")).json()
    assert config["cidade"] == f"Diadema, Piracicaba, Saltinho e {SBC}"
    assert config["lote"] == "cd, .dv, .pi e .sp"
    assert (config["local"]["cidade"], config["local"]["lote"]) == (SBC, "sp")  # o "alterar local"
    contas = {x["nome"]: (x.get("tag"), x.get("cidade")) for x in config["contas"]}
    assert contas["lojapi"] == ("pi", "Piracicaba") and contas["sem"] == (None, None)
    acesso = (await tela.get("/api/flex/acesso")).json()
    assert acesso["lote"] == config["lote"]
    em_pi = flex_local.dos_textos(mesa.c.iid["lojapi"])
    motivo = "saldo Flex 0 em dg010.pi: precisa de 3 para ligar"
    frase = flex_textos.motivo_claro(motivo, em_pi)
    assert "Piracicaba" in frase and SBC not in frase


async def test_o_selo_de_cada_pedido_diz_de_onde_ele_sai(mesa, tela, db):
    """Controle de Estoque e Logística. Fora de "ativo" o campo nem vem: a tela diz o local."""
    await _ativar(mesa)
    await mesa.vender("1001", "lojapi", "dg010.ci")
    await mesa.vender("1002", "sem", "dg010.ci")
    await mesa.vender("1003", "lojasp", "dg010.ci", flex=False)
    await mesa.ler()
    saiu = update(BlingOrder).values(situacao="15", em_andamento_data=func.current_date())
    await db.execute(saiu)
    for numero in ("1001", "1002", "1003"):
        db.add(
            Logistica(
                pedido_bling=numero, plataforma="Shopee", meli_status={}, conta="x",
                envio_flex=numero != "1003",
            )  # fmt: skip
        )
    await db.commit()

    async def saidas():
        estoque = (await tela.get("/api/estoque/pedidos?data_inicio=2020-01-01")).json()["data"]
        linhas = (await tela.get("/api/logistica")).json()
        assert len(estoque) == len(linhas) == 3
        return [
            {x["pedido_bling"]: x["flex_saida"] for x in lista if "flex_saida" in x}
            for lista in (estoque, linhas)
        ]

    de_cada = {
        "1001": {"cidade": "Piracicaba", "lote": "pi"}, "1002": {"cidade": SBC, "lote": "sp"}
    }  # fmt: skip
    assert await saidas() == [de_cada, de_cada]
    _chave(mesa, "observar")
    assert await saidas() == [{}, {}]


async def test_a_chave_volta_e_a_tela_diz_a_cidade_do_pedido(mesa, tela):
    await _ativar(mesa)
    await mesa.vender("1001", "lojapi", ("dg020.ci", 3))
    await mesa.vender("1002", "lojasp", ("dg020.ci", 9))
    await mesa.rodada()
    _chave(mesa, "desligado")
    await mesa.rodada()
    vistos = {p["numero"]: p for p in (await tela.get("/api/flex/pedidos")).json()}
    assert (vistos["1001"]["lote"], vistos["1001"]["cidade"]) == ("pi", "Piracicaba")
    assert vistos["1002"]["lote"] == "sp" and "cidade" not in vistos["1002"]


# ---- Item 8: a migration, e o código novo sem ela ----------------------------------------------


def _tabela(nome: str) -> str:
    return f'"{Base.metadata.schema}".{nome}'


async def _migrar(db, nome: str, schema: str) -> None:
    arquivo = Path(__file__).resolve().parent.parent / "alembic/versions/0560_flex_pedido_tag.py"
    spec = importlib.util.spec_from_file_location("migration_0560", arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = schema

    def rodar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, nome)()

    await (await db.connection()).run_sync(rodar)
    await db.commit()


async def test_migration_vai_e_volta(mesa, db):
    schema = Base.metadata.schema
    tabela = _tabela("flex_pedido")

    async def por(bling_id, lote):
        valores = f"({bling_id}, 'ml', '{lote}')"
        await db.execute(
            text(f"INSERT INTO {tabela} (bling_id, plataforma, lote) VALUES {valores}")
        )
        await db.commit()

    async def coluna(nome):
        q = text(
            "SELECT data_type, is_nullable, column_default, character_maximum_length"
            " FROM information_schema.columns"
            " WHERE table_schema = :s AND table_name = 'flex_pedido' AND column_name = :n"
        )
        return [tuple(x) for x in await db.execute(q, {"s": schema, "n": nome})]

    await por(1, "cd")
    await por(2, "pi")
    try:
        await _migrar(db, "downgrade", schema)  # a tabela de hoje
        lotes = await db.execute(text(f"SELECT bling_id, lote FROM {tabela} ORDER BY 1"))
        assert [tuple(x) for x in lotes] == [(1, "sp"), (2, "pi")]
        assert await coluna("tag_da_conta") == []
        with pytest.raises(Exception, match="ck_flex_pedido_lote"):
            await por(3, "cd")
        await db.rollback()
    finally:
        await _migrar(db, "upgrade", schema)
    await por(3, "cd")
    assert await coluna("tag_da_conta") == [("boolean", "YES", None, None)]
    [(tipo, nulo, padrao, tamanho)] = await coluna("lote")
    assert (tipo, nulo, tamanho) == ("text", "NO", None) and padrao.startswith("'sp'")
    n = await db.execute(text(f"SELECT count(*), count(tag_da_conta) FROM {tabela}"))
    assert tuple(n.one()) == (3, 0)


@pytest.mark.parametrize("valor", ["desligado", "observar", "ativo", "ativo, com outras tags"])
async def test_codigo_novo_sem_a_migration(mesa, tela, db, valor):
    """O banco de hoje com o código novo: tudo igual, e "ativo" vale como "observar"."""
    _chave(mesa, "desligado")
    await _foto(mesa, tela)
    _chave(mesa, "desligado")
    hoje = await _foto(mesa, tela)
    await _migrar(db, "downgrade", Base.metadata.schema)
    try:
        for conta in ("atlas", "lojasp", *(["pira", "lojapi", "poofy"] if "," in valor else ())):
            await _usar(mesa, conta, CONTAS[conta][0])
        _chave(mesa, valor.split(",")[0])
        foto = await _foto(mesa, tela)
    finally:
        await db.rollback()
        await _migrar(db, "upgrade", Base.metadata.schema)
    if "ativo" in valor:
        assert any("pg_constraint" in x for x in foto.pop("sql"))  # as tags em uso são lidas
    if "," in valor:  # M-370: a conta em outra tag só desliga, pelo saldo dela
        foto = {k: v for k, v in foto.items() if k not in ("saldos", "telas")}
    assert foto == {k: hoje[k] for k in foto}


async def test_alterar_local_segue_com_a_lista_de_hoje(tela, db):
    assert flex_local.LOTES == ("ci", "pi", "ra", "sa", "sp")
    corpo = {"cidade": "Saltinho", "lote": "cd", "cidade_antes": SBC, "lote_antes": "sp"}
    r = await tela.put("/api/flex/local", json=corpo)
    assert r.status_code in (400, 422), r.text
    with pytest.raises(Exception, match="lote"):
        linha = f"INSERT INTO {_tabela('flex_local')} (id, cidade, lote) VALUES (1, 'x', 'cd')"
        await db.execute(text(linha))
    await db.rollback()


def test_o_que_nao_muda():
    from app.services.estoque_familia import LOTES_DE_VENDA
    from app.services.sku_tags import SUFFIX_TAGS

    assert frozenset({"ci", "ra", "sa", "pi", "sp"}) == LOTES_DE_VENDA
    assert "dv" not in SUFFIX_TAGS
    assert type(get_settings()).model_fields["flex_tag_por_conta"].default == "desligado"
