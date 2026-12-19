"""M-955 (15/12/2026, Prévia 168): Vendas › Faturamento › Comissão, o servidor.

Cobre a lista por equipe (os números têm de ser os da /api/faturamento), o estorno de 3 meses, o
lançamento no Financeiro (a foto, a chave, as recusas e o tudo ou nada), a conta excluída que
libera o mês, as pendências do mês fechado e a equipe que não sai com comissão lançada. Só dados
FALSOS; "hoje" é 15/12/2026.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text, update

from app.historico import nomes as historico
from app.historico import sql as historico_sql
from app.models import (
    BlingOrder,
    CellStatus,
    Company,
    ConciliacaoLoja,
    ConciliacaoPedido,
    Equipe,
    Integration,
    IntegrationPlatform,
    PricingAccount,
    PricingOverride,
    PricingPlatform,
    PricingProduct,
    Segment,
    SituacaoBling,
    StoreInfo,
    UserRole,
)
from app.models.centro_custo import CentroCusto
from app.models.comissao import ComissaoPagamento, ComissaoPagamentoPedido, ComissaoPendencias
from app.models.financeiro_contas import FinanceiroAgente, FinanceiroCategoria, FinanceiroConta
from app.models.financeiro_juncoes import FinanceiroJuncao
from app.services import comissao as svc
from app.services import comissao_pendencias, financeiro_lancar
from tests import financeiro_categoria_apoio as cat_apoio

ROTA = "/api/comissao"
LANCAR = f"{ROTA}/financeiro/lancar"
HOJE = date(2026, 12, 15)
BRASILIA = ZoneInfo("America/Sao_Paulo")
D = Decimal


@pytest.fixture(autouse=True)
def _hoje(monkeypatch):
    monkeypatch.setattr(financeiro_lancar, "hoje", lambda: HOJE)


class Cena:
    """Três lojas (duas da Equipe 1, uma da 2), com a Conciliação e os fornecedores."""

    def __init__(self, db, dono: UUID):
        self.db, self.dono, self.n = db, dono, 0
        self.lojas: dict[str, UUID] = {}
        self.integ: dict[str, UUID] = {}

    async def loja(self, nome: str, bling: str, equipe: int | None, inicio=date(2026, 8, 1)):
        i = Integration(
            user_id=self.dono,
            platform=IntegrationPlatform.SHOPEE,
            name=nome,
            credentials=b"x",
            status="active",
        )
        self.db.add(i)
        await self.db.flush()
        s = StoreInfo(
            user_id=self.dono,
            platform="shopee",
            account_name=nome,
            bling_store_id=bling,
            sales_team=equipe,
            commercial_team=None if equipe is None else equipe - 100,
            integration_id=i.id,
        )
        self.db.add(s)
        self.db.add(
            ConciliacaoLoja(
                integration_id=i.id, platform=i.platform, conta=nome, ativa=True, inicio=inicio
            )
        )
        await self.db.flush()
        self.lojas[nome], self.integ[nome] = s.id, i.id

    def pedido(self, loja, bling, dia, total, *, situacao="83953", sobrou=None, custo=None) -> int:
        """Um pedido de 2 itens (o total se repete em cada linha, como no sistema)."""
        self.n += 1
        id_, quando = 770000 + self.n, datetime.fromisoformat(f"{dia}T12:00:00-03:00")
        for item in range(2):
            self.db.add(
                BlingOrder(
                    bling_id=id_,
                    numero=f"N{self.n}",
                    item_codigo=f"sku-{item}",
                    item_index=item,
                    situacao=situacao,
                    total=D(total),
                    data=quando,
                    loja=bling,
                )
            )
        if sobrou is not None:
            self.db.add(
                ConciliacaoPedido(
                    integration_id=self.integ[loja],
                    platform=IntegrationPlatform.SHOPEE,
                    pedido_bling=f"N{self.n}",
                    bling_id=id_,
                    conta=loja,
                    data_pedido=quando,
                    situacao_bling="Entregue",
                    situacao="bateu",
                    sobrou=D(sobrou),
                    custo=D(custo),
                )
            )
        return id_


@pytest_asyncio.fixture
async def cena(db, make_user, auth_as):
    dono = await make_user(role=UserRole.ADMIN)
    auth_as(dono)
    c = Cena(db, dono.id)
    await c.loja("alfa", "4001", 101)
    await c.loja("beta", "4002", 101)
    await c.loja("gama", "4003", 102)
    await c.loja("sem equipe", "4004", None)
    # Equipe 1 em dezembro: 1.000,00 + 234,56 + 0,55; a margem, (300 + 20 − 0) ÷ (500 + 100).
    c.pedido("alfa", "4001", "2026-12-02", "1000.00", sobrou="300.00", custo="500.00")
    c.pedido("alfa", "4001", "2026-12-03", "234.56", situacao="6")
    c.pedido("beta", "4002", "2026-12-04", "0.55", situacao="15", sobrou="20.00", custo="100.00")
    c.pedido("gama", "4003", "2026-12-05", "800.00", sobrou="-10.00", custo="400.00")
    c.pedido("sem equipe", "4004", "2026-12-05", "50.00")
    # Não contam: Em digitação, Cancelado e outro mês.
    c.pedido("alfa", "4001", "2026-12-06", "99.00", situacao="21")
    c.pedido("alfa", "4001", "2026-12-07", "77.00", situacao="12")
    c.pedido("alfa", "4001", "2026-11-20", "500.00")
    agentes = [FinanceiroAgente(papel="fornecedor", nome=f"Fornecedor {n}") for n in (1, 2)]
    db.add_all(agentes)
    if not await db.get(SituacaoBling, 83957):
        db.add(SituacaoBling(id=83957, nome="Aguardando Devolução"))
    await db.flush()
    c.agentes = [a.id for a in agentes]
    for id_, pct, agente in ((101, "0.40", 0), (102, "0.40", 1), (103, "1.00", None)):
        await db.execute(
            update(Equipe)
            .where(Equipe.id == id_)
            .values(
                comissao_pct=D(pct), fornecedor_id=None if agente is None else c.agentes[agente]
            )
        )
    await db.commit()
    return c


async def _mes(client, mes="2026-12") -> dict[int, dict]:
    r = await client.get(ROTA, params={"mes": mes})
    assert r.status_code == 200, r.text
    assert r.json()["mes"] == mes
    return {x["equipe_id"]: x for x in r.json()["linhas"]}


async def _lancar(client, vistos: dict[int, float], mes="2026-12", chave=None, vence="2026-12-20"):
    corpo = {
        "mes": mes,
        "equipes": [{"equipe_id": e, "valor_visto": v} for e, v in vistos.items()],
        "vencimento": vence,
    }
    return await client.post(
        LANCAR, json=corpo, headers={"Idempotency-Key": chave or f"chave-{uuid4()}"}
    )


async def _paga(client, *equipes: int, mes="2026-12") -> list[dict]:
    """Lança pelo valor que a tela mostra, como a janela do Financeiro."""
    linhas = await _mes(client, mes)
    r = await _lancar(client, {e: linhas[e]["a_pagar"] for e in equipes}, mes)
    assert r.status_code == 201, r.text
    return r.json()["contas"]


async def _contas(db) -> int:
    return await db.scalar(select(func.count(FinanceiroConta.id)))


async def _situacao(db, bling_id: int, situacao: str, **campos) -> None:
    await db.execute(
        update(BlingOrder)
        .where(BlingOrder.bling_id == bling_id)
        .values(situacao=situacao, **campos)
    )
    await db.commit()


# --------------------------------------------------------------------------------------- a lista
async def test_so_administrador(client, db, make_user, auth_as):
    auth_as(await make_user(role=UserRole.USER))
    for r in (
        await client.get(ROTA, params={"mes": "2026-12"}),
        await client.get(f"{ROTA}/estorno", params={"mes": "2026-12", "equipe_id": 101}),
        await _lancar(client, {101: 1}),
    ):
        assert r.status_code == 403, r.text
    assert await _contas(db) == 0


@pytest.mark.parametrize("mes", ["2026-13", "2026-1", "dez", "", "2026-12-01"])
async def test_mes_invalido(client, cena, mes):
    assert (await client.get(ROTA, params={"mes": mes})).status_code == 422


async def test_uma_linha_por_equipe_com_os_numeros_da_aba_faturamento(client, cena):
    linhas = await _mes(client)
    assert [x["nome"] for x in linhas.values()] == ["Equipe 1", "Equipe 2", "Equipe 3"]
    assert linhas[101] == {
        "equipe_id": 101,
        "numero": 1,
        "nome": "Equipe 1",
        "fornecedor": {"id": str(cena.agentes[0]), "nome": "Fornecedor 1"},
        "faturamento": 1235.11,
        "pedidos": 3,
        "margem": pytest.approx(320 / 600),
        "pendencias": None,
        "pct": 0.4,
        "comissao": 4.94,
        "estorno": 0,
        "estorno_mes": "2026-09",
        "a_pagar": 4.94,
        "pago": None,
    }
    assert (linhas[102]["faturamento"], linhas[102]["comissao"]) == (800, 3.2)
    assert linhas[102]["margem"] == pytest.approx(-10 / 400)
    # Equipe sem loja: zerada, com o % dela; sem Fornecedor.
    vazia = linhas[103]
    assert (vazia["faturamento"], vazia["margem"], vazia["a_pagar"]) == (0, None, 0)
    assert (vazia["pct"], vazia["fornecedor"]) == (1, None)

    # A conferência do dono: a soma das lojas de cada equipe na aba Faturamento.
    aba = await client.get(
        "/api/faturamento", params={"start": "2026-12-01T00:00:00", "end": "2027-01-01T00:00:00"}
    )
    for equipe in (101, 102):
        lojas = [x for x in aba.json()["itens"] if x["equipe"] == equipe]
        assert round(sum(x["faturamento"] for x in lojas), 2) == linhas[equipe]["faturamento"]
        assert sum(x["pedidos"] for x in lojas) == linhas[equipe]["pedidos"]


async def test_a_margem_segue_o_total_da_aba(client, db, cena):
    """Fora a conta com o mês antes do início da Conciliação e a conta sem pedido (com o Ads
    dela)."""
    await cena.loja("nova", "4005", 102, inicio=date(2026, 12, 10))
    cena.pedido("nova", "4005", "2026-12-12", "100.00", sobrou="90.00", custo="10.00")
    await cena.loja("parada", "4006", 102)
    await db.commit()
    linha = (await _mes(client))[102]
    assert linha["faturamento"] == 900
    assert linha["margem"] == pytest.approx(-10 / 400)


async def test_equipe_sem_porcentagem_nao_tem_comissao(client, db, cena):
    await db.execute(update(Equipe).where(Equipe.id == 101).values(comissao_pct=None))
    await db.commit()
    linha = (await _mes(client))[101]
    assert (linha["pct"], linha["comissao"], linha["a_pagar"]) == (None, None, None)
    assert linha["faturamento"] == 1235.11
    r = await _lancar(client, {101: 0})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "sem_comissao")


async def test_ordem_a_z_pelo_nome(client, db, cena):
    await db.execute(update(Equipe).where(Equipe.id == 101).values(nome="Zeta"))
    await db.execute(update(Equipe).where(Equipe.id == 103).values(nome="Equipe 10"))
    await db.commit()
    linhas = (await client.get(ROTA, params={"mes": "2026-12"})).json()["linhas"]
    assert [x["nome"] for x in linhas] == ["Equipe 2", "Equipe 10", "Zeta"]


# --------------------------------------------------------------------------------------- lançar
async def test_lancar_gera_uma_conta_por_equipe_e_congela_o_mes(client, db, cena):
    contas = await _paga(client, 101, 102)
    assert [(c["equipe_id"], c["valor"]) for c in contas] == [(101, 4.94), (102, 3.2)]
    conta = await db.get(FinanceiroConta, UUID(contas[0]["conta_id"]))
    assert (conta.tipo, conta.agente_id, conta.valor) == ("pagar", cena.agentes[0], D("4.94"))
    assert (conta.vencimento, conta.emissao, conta.origem) == (date(2026, 12, 20), HOJE, "comissao")
    assert conta.observacao == "Comissão dez/26 · Equipe 1 · faturamento R$ 1.235,11"

    foto = await db.scalar(select(ComissaoPagamento).where(ComissaoPagamento.equipe_id == 101))
    assert (foto.competencia, foto.pedidos) == (date(2026, 12, 1), 3)
    assert (foto.sobrou, foto.ads, foto.custo) == (D("320.00"), D("0.00"), D("600.00"))
    assert (foto.valor, foto.estorno, foto.lancado_por) == (D("4.94"), D("0.00"), cena.dono)
    pedidos = (
        await db.execute(
            select(ComissaoPagamentoPedido.numero, ComissaoPagamentoPedido.total)
            .where(ComissaoPagamentoPedido.pagamento_id == foto.id)
            .order_by(ComissaoPagamentoPedido.numero)
        )
    ).all()
    assert [tuple(p) for p in pedidos] == [
        ("N1", D("1000.00")),
        ("N2", D("234.56")),
        ("N3", D("0.55")),
    ]

    # Venda nova depois do lançamento: o mês lançado não se mexe, a equipe aberta sim.
    cena.pedido("alfa", "4001", "2026-12-14", "5000.00")
    await db.execute(update(Equipe).where(Equipe.id == 101).values(comissao_pct=D("9.00")))
    await db.commit()
    linha = (await _mes(client))[101]
    assert (linha["faturamento"], linha["pct"], linha["a_pagar"]) == (1235.11, 0.4, 4.94)
    assert linha["margem"] == pytest.approx(320 / 600, abs=1e-6)
    hoje = datetime.now(BRASILIA).date().isoformat()
    assert linha["pago"] == {"em": hoje, "conta_id": contas[0]["conta_id"]}
    assert (await _mes(client))[103]["pago"] is None


async def test_o_mesmo_envio_devolve_as_mesmas_contas(client, db, cena):
    chave = f"envio-{uuid4()}"
    um = await _lancar(client, {102: 3.2, 101: 4.94}, chave=chave)
    dois = await _lancar(client, {102: 3.2, 101: 4.94}, chave=chave)
    assert (um.status_code, dois.status_code) == (201, 201)
    ids = [{c["equipe_id"]: c["conta_id"] for c in r.json()["contas"]} for r in (um, dois)]
    assert ids[0] == ids[1] and len(ids[0]) == 2
    assert await _contas(db) == 2
    # A mesma chave com outro corpo, mesmo de outra equipe: recusada.
    for vistos in ({101: 4.94}, {103: 0}):
        r = await _lancar(client, vistos, chave=chave)
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "idempotency_conflito")
    assert await _contas(db) == 2


async def test_sem_chave_da_tela(client, db, cena):
    corpo = {
        "mes": "2026-12",
        "equipes": [{"equipe_id": 101, "valor_visto": 4.94}],
        "vencimento": "2026-12-20",
    }
    r = await client.post(LANCAR, json=corpo)
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "idempotency_key")
    assert await _contas(db) == 0


async def test_recusas_sao_tudo_ou_nada(client, db, cena):
    casos = [
        ({101: 4.94, 102: 3.19}, 409, "valor_mudou", 102),
        ({101: 4.94, 103: 0}, 422, "sem_fornecedor", 103),
        ({101: 4.94, 999: 1}, 404, "equipe_nao_encontrada", 999),
    ]
    for vistos, status, code, equipe in casos:
        r = await _lancar(client, vistos)
        detalhe = r.json()["detail"]
        assert (r.status_code, detalhe["code"], detalhe["equipe_id"]) == (status, code, equipe)
        assert detalhe["message"]
    assert (
        "Escolha o Fornecedor da equipe em Cadastros › Venda › Equipe"
        in ((await _lancar(client, {103: 0})).json()["detail"]["message"])
    )
    for corpo_ruim in ({"mes": "2027-01"}, {"vence": "1026-12-20"}):
        r = await _lancar(client, {101: 4.94 if "vence" in corpo_ruim else 0}, **corpo_ruim)
        assert (r.status_code, r.json()["detail"]["code"]) in (
            (422, "mes_futuro"),
            (422, "vencimento"),
        )
    await db.execute(update(Equipe).where(Equipe.id == 103).values(fornecedor_id=cena.agentes[0]))
    await db.commit()
    r = await _lancar(client, {103: 0})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "sem_valor")
    assert await _contas(db) == 0
    assert await db.scalar(select(func.count(ComissaoPagamento.id))) == 0
    assert await db.scalar(select(func.count(ComissaoPagamentoPedido.id))) == 0


async def test_a_mesma_equipe_duas_vezes_e_lista_vazia(client, db, cena):
    cabecalho = {"Idempotency-Key": f"chave-{uuid4()}"}
    for equipes in ([{"equipe_id": 101, "valor_visto": 4.94}] * 2, []):
        corpo = {"mes": "2026-12", "equipes": equipes, "vencimento": "2026-12-20"}
        assert (await client.post(LANCAR, json=corpo, headers=cabecalho)).status_code == 422
    assert await _contas(db) == 0


async def test_mes_lancado_nao_lanca_de_novo(client, db, cena):
    await _paga(client, 101)
    r = await _lancar(client, {101: 4.94})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "ja_lancado")
    assert "dez/26" in r.json()["detail"]["message"]
    assert await _contas(db) == 1


async def test_a_loja_que_trocou_de_equipe_nao_e_paga_as_duas(client, db, cena):
    """A Equipe 1 lançou dezembro com a loja alfa; a alfa passa para a Equipe 2: as mesmas vendas
    não entram na comissão dela."""
    conta = (await _paga(client, 101))[0]["conta_id"]
    await db.execute(
        update(StoreInfo).where(StoreInfo.id == cena.lojas["alfa"]).values(sales_team=102)
    )
    await db.commit()
    visto = (await _mes(client))[102]["a_pagar"]
    assert visto == 8.14  # 800,00 + 1.234,56 da alfa
    r = await _lancar(client, {102: visto})
    detalhe = r.json()["detail"]
    assert (r.status_code, detalhe["code"]) == (409, "loja_de_outra_equipe")
    assert detalhe["message"] == (
        "As vendas de dez/26 da conta alfa já entraram na comissão da Equipe 1. Para lançar com a"
        " Equipe 2, exclua primeiro a conta da Equipe 1 em Financeiro › Contas."
    )
    assert await _contas(db) == 1
    # Sem a conta da Equipe 1, a Equipe 2 lança.
    assert (await client.delete(f"/api/financeiro/contas/pagar/{conta}")).status_code in (200, 204)
    await _paga(client, 102)


async def test_dois_lancamentos_ao_mesmo_tempo_dao_uma_conta_so(client, db, cena):
    """Dois administradores (chaves diferentes) e o clique duplo (a mesma chave), de verdade em
    paralelo."""
    r = await asyncio.gather(_lancar(client, {101: 4.94}), _lancar(client, {101: 4.94}))
    assert sorted(x.status_code for x in r) == [201, 409]
    assert "já foi lançada" in next(x for x in r if x.status_code == 409).text
    chave = f"clique-{uuid4()}"
    r = await asyncio.gather(*(_lancar(client, {102: 3.2}, chave=chave) for _ in range(3)))
    assert [x.status_code for x in r] == [201] * 3
    assert len({x.json()["contas"][0]["conta_id"] for x in r}) == 1
    assert await _contas(db) == 2


async def test_a_venda_que_entra_com_a_janela_aberta_recusa(client, db, cena):
    visto = (await _mes(client))[101]["a_pagar"]
    cena.pedido("beta", "4002", "2026-12-15", "1000.00")
    await db.commit()
    r = await _lancar(client, {101: visto})
    detalhe = r.json()["detail"]
    assert (r.status_code, detalhe["code"]) == (409, "valor_mudou")
    assert "8,94" in detalhe["message"]
    assert (await _mes(client))[101]["a_pagar"] == 8.94
    assert await _contas(db) == 0


async def test_a_venda_que_entra_entre_a_conta_e_a_lista_de_pedidos(client, db, cena, monkeypatch):
    """A foto dos pedidos tem de somar o faturamento lançado."""
    de_verdade = svc._pedidos_do_mes

    async def com_um_a_menos(*args):
        pedidos = await de_verdade(*args)
        return {e: lista[1:] for e, lista in pedidos.items()}

    monkeypatch.setattr(svc, "_pedidos_do_mes", com_um_a_menos)
    r = await _lancar(client, {101: 4.94})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "valor_mudou")
    assert await _contas(db) == 0


async def test_excluir_a_conta_libera_o_mes(client, db, cena):
    conta = (await _paga(client, 101))[0]["conta_id"]
    cena.pedido("alfa", "4001", "2026-12-14", "1000.00")
    await db.commit()
    r = await client.delete(f"/api/financeiro/contas/pagar/{conta}")
    assert r.status_code in (200, 204), r.text
    linha = (await _mes(client))[101]
    assert (linha["pago"], linha["faturamento"], linha["a_pagar"]) == (None, 2235.11, 8.94)
    # Lança de novo: a mesma linha, com os números e os pedidos de agora.
    await _paga(client, 101)
    fotos = (await db.scalars(select(ComissaoPagamento))).all()
    assert [(f.faturamento, f.valor, f.pedidos) for f in fotos] == [(D("2235.11"), D("8.94"), 4)]
    assert await db.scalar(select(func.count(ComissaoPagamentoPedido.id))) == 4


async def test_m1107_pela_porta_com_a_empresa_da_equipe_sem_categoria_nem_centro(client, db, cena):
    """M-1107: a conta da Comissão sai pela porta única — a Empresa pagadora da Equipe, o Mês de
    referência = o mês da comissão e a origem = a foto do mês. A equipe sem empresa grava vazia; o
    2º lançamento da mesma foto é recusado. M-1121 (19/12/2026): a Regra de lançamento saiu — a
    conta entra SEM categoria e SEM centro de custo, mesmo com a linha antiga ainda preenchida."""
    empresa = Company(razao_social="EMPRESA FALSA M1107 LTDA", apelido=f"m1107-{uuid4().hex[:4]}")
    categoria = FinanceiroCategoria(
        nome=f"m1107 comissão {uuid4().hex[:4]}", tipo_id=await cat_apoio.tipo_id(db, "despesa")
    )
    centro = CentroCusto(nome=f"Centro M1107 {uuid4().hex[:4]}")
    db.add_all([empresa, categoria, centro])
    await db.flush()
    emp, cat, cc = empresa.id, categoria.id, centro.id  # o rollback do fim expira as instâncias
    db.add(
        FinanceiroJuncao(
            chave="comissao",
            nome="Comissão",
            regra={},
            empresa_origem="equipe",
            categoria_id=cat,
            centro_custo_id=cc,
        )
    )
    await db.execute(update(Equipe).where(Equipe.id == 101).values(company_id=emp))
    await db.commit()
    try:
        # Novembro (lançado em 15/12): o Mês de referência é o da comissão, não o da emissão.
        linhas = await _mes(client, "2026-11")
        r = await _lancar(client, {101: linhas[101]["a_pagar"]}, mes="2026-11")
        assert r.status_code == 201, r.text
        dezembro = await _paga(client, 102)
        fotos = {f.equipe_id: f for f in (await db.scalars(select(ComissaoPagamento))).all()}
        contas = {c.id: c for c in (await db.scalars(select(FinanceiroConta))).all()}
        nov = contas[UUID(r.json()["contas"][0]["conta_id"])]
        dez = contas[UUID(dezembro[0]["conta_id"])]
        assert (nov.company_id, nov.categoria_id, nov.centro_custo_id) == (emp, None, None)
        assert (nov.emissao, nov.competencia, nov.origem, nov.origem_id) == (
            HOJE,
            date(2026, 11, 1),
            "comissao",
            fotos[101].id,
        )
        assert (dez.company_id, dez.categoria_id, dez.competencia, dez.origem_id) == (
            None,
            None,
            date(2026, 12, 1),
            fotos[102].id,
        )
        assert await financeiro_lancar.ja_lancado(db, "comissao", fotos[102].id)
    finally:
        await db.rollback()
        await db.execute(update(Equipe).values(company_id=None))
        await db.execute(text("DELETE FROM financeiro_juncoes"))
        await db.execute(text("DELETE FROM financeiro_contas"))
        await db.execute(text("DELETE FROM financeiro_categorias WHERE id = :i"), {"i": cat})
        await db.commit()


# -------------------------------------------------------------------------------------- estorno
@pytest_asyncio.fixture
async def setembro(client, db, cena, monkeypatch):
    """Setembro lançado (2.000,00 × 0,40% = 8,00): a1 e a2 na alfa, b1 na beta."""
    ids = {
        "a1": cena.pedido("alfa", "4001", "2026-09-10", "1000.00"),
        "a2": cena.pedido("alfa", "4001", "2026-09-11", "250.00"),
        "b1": cena.pedido("beta", "4002", "2026-09-12", "750.00"),
    }
    await db.commit()
    ids["conta"] = (await _paga(client, 101, mes="2026-09"))[0]["conta_id"]
    return ids


async def _itens(client, mes="2026-12", equipe=101) -> list[dict]:
    r = await client.get(f"{ROTA}/estorno", params={"equipe_id": equipe, "mes": mes})
    assert r.status_code == 200, r.text
    return r.json()["itens"]


async def test_estorno_e_tudo_o_que_saiu_do_faturamento_de_3_meses_antes(
    client, db, cena, setembro
):
    assert (await _mes(client))[101]["estorno"] == 0
    assert await _itens(client) == []
    await _situacao(db, setembro["a1"], "83957", aguardando_devolucao_data=date(2026, 11, 3))
    await _situacao(db, setembro["b1"], "12")
    # Trocar a loja de equipe e o % do cadastro não muda o que foi pago em setembro.
    await db.execute(
        update(StoreInfo).where(StoreInfo.id == cena.lojas["beta"]).values(sales_team=102)
    )
    await db.execute(update(Equipe).where(Equipe.id == 101).values(comissao_pct=D("1.00")))
    await db.commit()
    linha = (await _mes(client))[101]
    # 1.234,56 × 1% = 12,35; estorno (1.000 + 750) × 0,40% = 7,00.
    assert (linha["comissao"], linha["estorno"], linha["a_pagar"]) == (12.35, 7, 5.35)
    assert linha["estorno_mes"] == "2026-09"
    itens = await _itens(client)
    assert [(i["numero"], i["loja"], i["total"]) for i in itens] == [
        ("N9", "alfa", 1000),
        ("N11", "beta", 750),
    ]
    assert itens[0]["situacao"] == "Aguardando Devolução"
    assert itens[0]["aguardando_devolucao_data"] == "2026-11-03"
    assert itens[1]["aguardando_devolucao_data"] is None
    # Só o mês certo e a equipe certa.
    assert (await _mes(client, "2026-11"))[101]["estorno"] == 0
    assert (await _mes(client))[102]["estorno"] == 0
    assert await _itens(client, "2026-11") == [] and await _itens(client, equipe=102) == []


async def test_pedido_excluido_do_sistema_tambem_saiu(client, db, cena, setembro):
    await db.execute(text("DELETE FROM bling_orders WHERE bling_id = :b"), {"b": setembro["a2"]})
    await db.commit()
    assert (await _mes(client))[101]["estorno"] == 1
    assert [(i["numero"], i["situacao"]) for i in await _itens(client)] == [("N10", None)]


async def test_o_estorno_entra_na_conta_e_fica_descontado(client, db, cena, setembro):
    await _situacao(db, setembro["a1"], "83957")
    contas = await _paga(client, 101)
    assert contas[0]["valor"] == 0.94  # 4,94 − 4,00
    conta = await db.get(FinanceiroConta, UUID(contas[0]["conta_id"]))
    assert conta.observacao == (
        "Comissão dez/26 · Equipe 1 · faturamento R$ 1.235,11 · estorno set/26 − R$ 4,00"
    )
    foto = await db.scalar(
        select(ComissaoPagamento).where(ComissaoPagamento.competencia == date(2026, 12, 1))
    )
    de = await db.get(ComissaoPagamento, foto.estorno_de_id)
    assert (foto.estorno, foto.valor, de.competencia) == (
        D("4.00"),
        D("0.94"),
        date(2026, 9, 1),
    )
    # O que cai depois não muda o mês lançado nem a lista dele.
    await _situacao(db, setembro["b1"], "12")
    assert (await _mes(client))[101]["estorno"] == 4
    assert [i["numero"] for i in await _itens(client)] == ["N9"]
    # Excluir a conta de dezembro libera o estorno, agora com os dois.
    r = await client.delete(f"/api/financeiro/contas/pagar/{conta.id}")
    assert r.status_code in (200, 204), r.text
    assert (await _mes(client))[101]["estorno"] == 7
    assert [i["numero"] for i in await _itens(client)] == ["N9", "N11"]
    assert (await _paga(client, 101))[0]["valor"] == -2.06


async def test_valor_negativo_vira_conta_negativa(client, db, cena, setembro):
    for p in ("a1", "a2", "b1"):
        await _situacao(db, setembro[p], "12")
    linha = (await _mes(client))[101]
    assert (linha["estorno"], linha["a_pagar"]) == (8, -3.06)
    contas = await _paga(client, 101)
    conta = await db.get(FinanceiroConta, UUID(contas[0]["conta_id"]))
    assert conta.valor == D("-3.06")


async def test_sem_lancamento_de_3_meses_antes_nao_ha_estorno(client, db, cena, setembro):
    r = await client.delete(f"/api/financeiro/contas/pagar/{setembro['conta']}")
    assert r.status_code in (200, 204), r.text
    await _situacao(db, setembro["a1"], "12")
    assert (await _mes(client))[101]["estorno"] == 0
    assert await _itens(client) == []


async def test_nao_cobra_o_mesmo_estorno_duas_vezes(client, db, cena, setembro):
    """Setembro excluído DEPOIS de dezembro descontar o estorno dele: relançar com o faturamento de
    agora (já sem o pedido que caiu) descontaria de novo."""
    await _situacao(db, setembro["a1"], "12")
    dezembro = (await _paga(client, 101))[0]["conta_id"]
    assert (await client.delete(f"/api/financeiro/contas/pagar/{setembro['conta']}")).is_success
    visto = (await _mes(client, "2026-09"))[101]["a_pagar"]
    r = await _lancar(client, {101: visto}, "2026-09")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "estorno_ja_descontado")
    assert (await client.delete(f"/api/financeiro/contas/pagar/{dezembro}")).is_success
    assert (await _lancar(client, {101: visto}, "2026-09")).status_code == 201


# ----------------------------------------------------------------------------------- pendências
async def test_pendencias_do_mes_fechado_sao_as_do_ultimo_dia(client, db, cena):
    for dia, total in (
        (date(2026, 11, 29), 7),
        (date(2026, 11, 30), 12),
        (date(2026, 12, 1), 99),
        (date(2026, 12, 14), 5),
    ):
        db.add(ComissaoPendencias(equipe_id=101, dia=dia, total=total))
    db.add(ComissaoPendencias(equipe_id=102, dia=date(2026, 11, 3), total=0))
    await db.commit()
    novembro = await _mes(client, "2026-11")
    assert [novembro[e]["pendencias"] for e in (101, 102, 103)] == [12, 0, None]
    # O mês atual a tela conta agora; antes do robô não há foto.
    assert (await _mes(client))[101]["pendencias"] is None
    assert (await _mes(client, "2026-10"))[101]["pendencias"] is None


async def test_a_foto_do_dia_conta_como_a_tela(db, cena, monkeypatch):
    """Conta que a tela Vendas não mostra não entra: equipe só com ela fica sem foto ("—"),
    nunca com zero. Rodar de novo troca a do dia."""
    vezes = {"4001": 3, "4002": 4}

    async def cartoes(_session, _admin):
        return Counter({f"conta-{b}": n for b, n in vezes.items()})

    de_verdade = comissao_pendencias.comissao.periodo
    assert de_verdade(date(2026, 12, 1))[0] == datetime(2026, 12, 1)

    from app.routers import faturamento

    original = faturamento.list_faturamento
    blings = {str(cena.lojas[n]): b for n, b in (("alfa", "4001"), ("beta", "4002"))}

    async def com_contas(**k):
        aba = await original(**k)
        for x in aba.itens:
            x.contas_preco = [f"conta-{blings.get(x.store_id, 'fora-da-tela')}"]
        return aba

    monkeypatch.setattr(comissao_pendencias, "_cartoes", cartoes)
    monkeypatch.setattr(faturamento, "list_faturamento", com_contas)
    assert await comissao_pendencias.fotografar(db) == {"equipes": 1, "cartoes": 7}
    vezes["4001"] = 0
    await comissao_pendencias.fotografar(db)
    await db.commit()
    db.expire_all()
    linhas = (await db.scalars(select(ComissaoPendencias))).all()
    assert [(x.equipe_id, x.dia, x.total) for x in linhas] == [(101, HOJE, 4)]


async def test_a_foto_do_dia_com_a_grade_de_verdade(client, db, cena):
    """Pelas mesmas leituras da tela, nas três categorias: a conta da alfa (Equipe 1) está na Vendas
    sem integração, então cada linha dela tem cartão; a da gama, integrada, só a linha com erro."""
    raizes = {}
    for slug in comissao_pendencias.CATEGORIAS:
        raiz = Segment(slug=slug, name=slug.title())
        db.add(raiz)
        await db.flush()
        folha = Segment(slug=f"{slug}-folha", name="Folha", parent_id=raiz.id)
        db.add(folha)
        await db.flush()
        raizes[slug] = (raiz.id, folha.id)
    celular, folha = raizes["celular"]
    produtos = [
        PricingProduct(user_id=cena.dono, sku=f"teste{n}", name=f"Teste {n}", segment_id=folha)
        for n in (1, 2, 3)
    ]
    contas = [
        PricingAccount(
            user_id=cena.dono,
            name=nome,
            platform=PricingPlatform.SHOPEE,
            segment_id=celular,
            store_info_id=cena.lojas[nome],
            integration_id=cena.integ[nome] if nome == "gama" else None,
        )
        for nome in ("alfa", "gama")
    ]
    db.add_all([*produtos, *contas])
    await db.flush()
    db.add(
        PricingOverride(
            user_id=cena.dono,
            pricing_product_id=produtos[0].id,
            pricing_account_id=contas[1].id,
            cell_status=CellStatus.ERROR,
        )
    )
    await db.commit()
    assert await comissao_pendencias.fotografar(db) == {"equipes": 2, "cartoes": 4}
    await db.commit()
    fotos = (await db.scalars(select(ComissaoPendencias))).all()
    assert {x.equipe_id: x.total for x in fotos} == {101: 3, 102: 1}


# ----------------------------------------------------------------------- o cadastro e o Histórico
async def test_equipe_com_comissao_lancada_nao_sai_do_cadastro(client, db, cena):
    conta = (await _paga(client, 102))[0]["conta_id"]
    lote = "/api/equipes/excluir-varios"
    r = await client.post(lote, json={"ids": [102], "so_conferir": True})
    assert "tem comissão lançada (a última, de dez/26)" in r.text
    corpo = {"ids": [102], "confirmados": ["102"], "vistos": {"102": "1 conta"}}
    r = await client.post(lote, json={**corpo, "transferir_para": 101})
    assert r.json()["excluidos"] == [] and "tem comissão lançada" in r.text
    assert await db.scalar(
        select(StoreInfo.sales_team).where(StoreInfo.account_name == "gama")
    ) == (102)
    # A conta excluída solta a equipe, e a foto sem conta vai junto.
    assert (await client.delete(f"/api/financeiro/contas/pagar/{conta}")).is_success
    r = await client.post(lote, json={**corpo, "transferir_para": 101})
    assert r.json()["excluidos"] == ["102"], r.text
    assert await db.scalar(select(func.count(ComissaoPagamento.id))) == 0


def test_historico():
    assert historico.tela_da_api("/api/comissao") == "Vendas › Faturamento › Comissão"
    assert historico.TABELAS["comissao_pagamentos"] == "Comissão (Vendas › Faturamento)"
    assert ("POST", LANCAR) in historico.ACOES
    assert not historico_sql.EXCLUIDAS.search("comissao_pagamentos")
    for tabela in ("comissao_pagamento_pedidos", "comissao_pendencias", "conferencia_pagamentos"):
        assert historico_sql.EXCLUIDAS.search(tabela)


def test_o_robo_esta_no_worker():
    from app.worker import WorkerSettings, comissao_pendencias_diaria

    assert comissao_pendencias_diaria in WorkerSettings.functions
    cron = next(c for c in WorkerSettings.cron_jobs if c.coroutine is comissao_pendencias_diaria)
    assert (cron.hour, cron.minute, cron.run_at_startup) == (2, 40, False)  # 23:40 de Brasília
