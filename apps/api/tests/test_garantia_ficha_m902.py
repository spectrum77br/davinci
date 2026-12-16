"""M-902 (15/12/2026): GET /api/garantias/sac/{id}/ficha — a ficha do pedido pela garantia.

A ficha é a da Caixa (`services/atendimento/ficha_pedido.py`), do pedido da venda ligada ao caso do
SAC, só para ler, com o bloco "garantia". O ERP é o do teste da ficha da Caixa (uma base SQLite
temporária, ligada por dentro). Clientes, pedidos e protocolos são inventados.

O que estes testes seguram:
  - nenhum botão, nem para o administrador que tem Pedidos; a máscara é a da Caixa;
  - 403 para quem não lê o Atendimento e 404 fora do escopo, antes de ler o ERP;
  - sem venda, ERP fora e pedido fora do sistema: 200 com o motivo, e a garantia vem do banco;
  - o bloco: conta de hoje, entrega, prazos e o conserto, com os reais só para o administrador;
  - nada é gravado.
"""

# ruff: noqa: F811
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.models import BlingOrder, GarantiaLog, UserRole
from app.models.pricing import StoreInfo
from app.models.refund import Refund
from app.services import garantia as svc
from app.services import garantia_resumo, pedido_alteracoes
from app.services.atendimento import acesso, escopo, ficha_pedido
from tests.conftest import _make_user
from tests.lojas_da_pessoa import dar_lojas
from tests.test_atendimento_ficha_pedido import (
    CEP,
    CPF,
    N_SHOPEE,
    N_TEMU,
    PODE,
    RUA,
    SHOPEE,
    TELEFONE,
    _limpa_kits,  # noqa: F401
    _limpo,  # noqa: F401
    dono,  # noqa: F401
    erp,  # noqa: F401
    liberado,  # noqa: F401
)
from tests.test_garantia_resumo import _devolucao
from tests.test_garantia_sac_rotas import _caso, _garantia
from tests.test_garantias_router import _loja_padrao

# M-959: a Caixa do Atendimento pelo grupo.
CAIXA = {"atendimento_caixa": {"view": True}}

# `lojas_por_pessoa`: a regra de verdade do escopo (sem loja, nenhuma venda).
pytestmark = [pytest.mark.asyncio, pytest.mark.lojas_por_pessoa]

LE = {"atendimento": {"view": True}, **CAIXA}
ENTREGA = date(2026, 10, 6)


@pytest.fixture
def make_user(db):
    """Quem não é admin vem só com a loja "L1" (a da garantia do caso): escopo restrito."""

    async def _f(**kwargs):
        u = await _make_user(db, **kwargs)
        if u.role != UserRole.ADMIN:
            _integ, ficha = await _loja_padrao(db)
            await dar_lojas(db, u, escopo.chave(escopo.FICHA, ficha.id))
        return u

    return _f


async def ler(client, sac_id, **params) -> dict:
    r = await client.get(f"/api/garantias/sac/{sac_id}/ficha", params=params)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "private, no-store"
    return r.json()


async def _venda(db, numero=N_SHOPEE, **extra):
    extra.setdefault("entrega", ENTREGA)
    g = await _garantia(db, numero, sku="dg090.pi+a001.pi", **extra)
    return g, await _caso(db, g)


# ── A ficha ───────────────────────────────────────────────────────────────


async def test_a_ficha_da_venda_so_para_ler(db, client, erp, liberado):
    """Quem tem Pedidos vê o dado inteiro e o frete da plataforma, e mesmo assim nenhum botão."""
    g, caso = await _venda(db)
    f = await ler(client, caso.id)
    assert (f["estado"], f["numero"], f["numero_loja"]) == ("ficha", N_SHOPEE, SHOPEE)
    assert f["cliente"]["documento"] == CPF and f["endereco"]["endereco"] == RUA
    assert (f["endereco"]["cep"], f["endereco"]["telefone"]) == (CEP, TELEFONE)
    assert f["totais"]["total"] == 3095 and f["totais"]["ve_frete_plataforma"] is True
    assert [p["sku"] for p in f["produtos"]] == ["dg090.pi+a001.pi"]
    assert {p: f[p] for p in PODE} == dict.fromkeys(PODE, False)
    assert f["motivo"] is None and f["estoque"] is None and f["aviso_nota"] is None
    assert f["garantia"]["garantia_id"] == g.id


async def test_nem_confere_se_a_pessoa_pode_alterar(
    db,
    client,
    erp,
    liberado,
    monkeypatch,
):
    """Sem a régua dos produtos (que para a equipe vai ao ERP) e sem a leitura do estoque."""

    async def _nunca(*a, **k):
        raise AssertionError("a ficha da garantia é só para ler")

    monkeypatch.setattr(ficha_pedido, "_pode_nos_produtos", _nunca)
    monkeypatch.setattr(pedido_alteracoes, "_estoque_para_a_tela", _nunca)
    _g, caso = await _venda(db)
    assert (await ler(client, caso.id))["estado"] == "ficha"


async def test_sem_pedidos_o_dado_sai_mascarado_do_servidor(
    db,
    client,
    erp,
    make_user,
    auth_as,
    dono,
):
    """A leitora da loja e o administrador fora da lista do ERP: a máscara da Caixa."""
    _g, caso = await _venda(db)
    for quem in (await make_user(permissions=LE), dono):
        auth_as(quem)
        r = await client.get(f"/api/garantias/sac/{caso.id}/ficha")
        assert r.status_code == 200, r.text
        for real in (CPF, RUA, TELEFONE, CEP, "apto 4"):
            assert real not in r.text, real
        f = r.json()
        assert f["cliente"]["documento"] == "•••.•••.•••-••"
        assert (f["endereco"]["cep"], f["endereco"]["uf"]) == ("01310-•••", "SP")
        assert f["totais"]["ve_frete_plataforma"] is False
        assert f["totais"]["frete_plataforma"] is None
        assert not any(f[p] for p in PODE)


async def test_atualizar_pula_a_memoria(db, client, erp, liberado):
    _g, caso = await _venda(db)
    await ler(client, caso.id)
    lidas = len(erp.rede.pedidos)
    await ler(client, caso.id)
    assert len(erp.rede.pedidos) == lidas
    await ler(client, caso.id, atualizar=1)
    assert len(erp.rede.pedidos) == lidas * 2


# ── O acesso ──────────────────────────────────────────────────────────────


async def test_sem_acesso_nada_e_lido(
    db,
    client,
    erp,
    make_user,
    auth_as,
    monkeypatch,
):
    _g, caso = await _venda(db)
    sem_venda = await _caso(db, protocolo="US-26-0102")
    auth_as(await make_user(permissions=LE))
    with monkeypatch.context() as m:
        m.setattr(acesso, "ve_garantia", lambda _u: False)
        r = await client.get(f"/api/garantias/sac/{caso.id}/ficha")
        assert r.status_code == 403 and r.json()["detail"]["resource"] == "atendimento"

    de_fora = await _make_user(db, permissions=LE)  # lê o Atendimento, sem a loja da garantia
    da_loja = await make_user(permissions=LE)
    for quem, qual in ((de_fora, caso.id), (da_loja, sem_venda.id), (da_loja, 999_999)):
        auth_as(quem)
        r = await client.get(f"/api/garantias/sac/{qual}/ficha")
        assert (r.status_code, r.json()["detail"]["code"]) == (404, "sac_nao_encontrado")
    assert erp.rede.pedidos == []


# ── Sem ficha ─────────────────────────────────────────────────────────────


async def test_sem_venda_nao_e_erro(db, client, erp, liberado):
    caso = await _caso(db)
    f = await ler(client, caso.id)
    assert (f["estado"], f["motivo"], f["texto"], f["garantia"]) == (
        "sem_ficha",
        "sem_venda",
        "Venda não reconhecida.",
        None,
    )
    assert erp.rede.pedidos == []


async def test_erp_fora_a_garantia_vem_do_banco(db, client, erp, liberado):
    g, caso = await _venda(db)
    erp.rede.fora = True
    f = await ler(client, caso.id)
    assert (f["estado"], f["motivo"]) == ("sem_ficha", "erp_fora")
    assert (f["garantia"]["garantia_id"], f["garantia"]["pedido"]) == (g.id, N_SHOPEE)


async def test_o_pedido_que_o_erp_nao_tem(db, client, erp, liberado):
    _g, caso = await _venda(db, "600001")
    f = await ler(client, caso.id)
    assert (f["estado"], f["motivo"]) == ("sem_ficha", "nao_encontrado")
    assert f["garantia"]["pedido"] == "600001"


async def test_outro_pedido_com_esse_numero_na_loja_nao_serve(
    db,
    client,
    erp,
    liberado,
):
    """O pedido da garantia saiu do espelho e outro tem aquele número na loja: não é a venda."""
    _g, caso = await _venda(db)
    await db.execute(
        update(BlingOrder)
        .where(BlingOrder.numero == N_SHOPEE)
        .values(numero=N_TEMU, numeroloja=N_SHOPEE)
    )
    await db.commit()
    f = await ler(client, caso.id)
    assert (f["estado"], f["motivo"]) == ("sem_ficha", "fora_do_sistema")
    assert f["garantia"]["pedido"] == N_SHOPEE and f["cliente"] is None
    assert erp.rede.pedidos == []


# ── O bloco "garantia" ────────────────────────────────────────────────────


async def test_o_bloco_da_garantia(
    db,
    client,
    erp,
    liberado,
    monkeypatch,
):
    monkeypatch.setattr(svc, "hoje", lambda: date(2026, 12, 15))
    await _loja_padrao(db)
    g, caso = await _venda(db, conta="nome antigo")
    await db.execute(
        update(StoreInfo).where(StoreInfo.bling_store_id == "L1").values(account_name="de hoje")
    )
    await db.commit()
    b = (await ler(client, caso.id))["garantia"]
    assert (b["pedido"], b["pedido_loja"]) == (N_SHOPEE, f"MKT{N_SHOPEE}")
    assert (b["plataforma"], b["conta"]) == ("shopee", "de hoje")
    assert (b["nf_numero"], b["nf_serie"]) == (g.nf_numero, "")
    assert (b["entrega"]["data"], b["entrega"]["origem"]) == ("2026-10-06", "shopee")
    assert (b["prazo_meses"], b["fim_garantia"]) == (12, "2027-10-06")
    assert b["hardware"] == {
        "fim": "2027-01-06",
        "dias_total": 92,
        "dias_restantes": 22,
        "coberto_hoje": True,
    }
    assert (b["software"]["fim"], b["software"]["coberto_hoje"]) == ("2027-10-06", True)
    assert b["conserto"] is None


async def test_sem_a_ficha_da_loja_e_sem_a_entrega(db, client, erp, liberado):
    _g, caso = await _venda(db, conta="nome gravado", entrega=None, prazo=None)
    b = (await ler(client, caso.id))["garantia"]
    assert b["conta"] == "nome gravado" and b["entrega"]["data"] is None
    assert [b[c] for c in ("prazo_meses", "fim_garantia", "hardware", "software")] == [None] * 4


async def test_no_tecnico_com_os_reais_so_para_o_administrador(
    db,
    client,
    erp,
    liberado,
    make_user,
    auth_as,
    monkeypatch,
):
    monkeypatch.setattr(svc, "hoje", lambda: date(2026, 12, 15))
    _g, caso = await _venda(db)
    await _devolucao(
        db,
        N_SHOPEE,
        "dg090.pi",
        "Manutenção",
        manutencao=True,
        conserto=150.0,
        prazo=datetime(2026, 12, 20, 15, tzinfo=UTC),
        em=datetime.now(UTC) - timedelta(days=2),
    )
    db.add(Refund(pedido_bling=N_SHOPEE, conta="Loja X", tipo="Manutenção", reembolso=-150))
    await db.commit()
    esperado = {"situacao": "no_tecnico", "rotulo": "No técnico · faltam 5 dias", "vencido": False}
    b = (await ler(client, caso.id))["garantia"]["conserto"]
    assert b == {**esperado, "rotulo": "No técnico · faltam 5 dias · R$ 150,00"}
    auth_as(await make_user(permissions=LE))
    assert (await ler(client, caso.id))["garantia"]["conserto"] == esperado


async def test_so_o_gasto_nao_aparece_para_quem_nao_ve_os_reais(
    db,
    client,
    erp,
    liberado,
    make_user,
    auth_as,
    monkeypatch,
):
    _g, caso = await _venda(db)

    async def _so_gasto(session, garantias, dia, **k):
        return {g.id: garantia_resumo.Desfecho(perdido=80.0) for g in garantias}

    monkeypatch.setattr(garantia_resumo, "desfechos", _so_gasto)
    assert (await ler(client, caso.id))["garantia"]["conserto"]["rotulo"] == "Gasto · R$ 80,00"
    auth_as(await make_user(permissions=LE))
    r = await client.get(f"/api/garantias/sac/{caso.id}/ficha")
    assert r.json()["garantia"]["conserto"] is None


async def test_ler_nao_grava_nada(db, client, erp, liberado):
    g, caso = await _venda(db)

    def _guardado():
        return [{c.key: getattr(x, c.key) for c in type(x).__table__.columns} for x in (g, caso)]

    antes = _guardado()
    await ler(client, caso.id, atualizar=1)
    await db.refresh(g)
    await db.refresh(caso)
    assert _guardado() == antes
    assert await db.scalar(select(func.count()).select_from(GarantiaLog)) == 0
