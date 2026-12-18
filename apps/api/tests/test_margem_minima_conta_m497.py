"""M-497 (05/12/2026): a mínima do pedido na Margem vem da conta da Tabela de Preços Contas.

O dono: "a margem mínima deverá ser calculada com base nos preços que estão na tabela de preços
contas. O sistema acha o centro de custo do produto e compara com a margem que a conta tem
estabelecida"; caixinha "Obedece a margem mínima" desmarcada: "você pode aprovar até 0% de
margem. Menos que isso, vai pedir para confirmar".

A mínima do item (routers/margens._MARGEM_MINIMA_SQL), em FRAÇÃO:
  a) categoria de venda desmarcada → 0 (com ou sem conta);
  b) categoria marcada → Margem mínima (%) da conta ÷ 100 (25,00 → 0,25; 0,00 → 0);
  c) sem categoria; marcada sem conta ou com a mínima da conta vazia; categoria ou conta apagada
     → a mínima de antes (verificar_margem.margem_minima).
     M-506 (05/12/2026): (c) deixou de valer — a mínima vem VAZIA, o item ganha um motivo
     (sem_categoria / sem_conta / sem_minima) e fica em margem baixa com qualquer margem
     (tests/test_margem_motivo_sem_minima_m506.py cobre a regra nova inteira).
Vale na tela, no Excel, no Saldo Efetivo, no robô que segura, no Informar, no Vigia e no painel
do Atendimento; a mínima citada nos recados é a maior entre os itens em margem baixa.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BlingOrder,
    MargemAudit,
    OuvidoriaOcorrencia,
    PricingAccount,
    PricingPlatform,
    ProdutoCondicaoEspecial,
    Segment,
    SituacaoBling,
    User,
)

pytestmark = pytest.mark.asyncio

HOJE = date(2026, 12, 5)


def _margem_permissions() -> dict:
    return {"margem": {"view": True, "edit": True, "delete": False}}


class _Cena:
    def __init__(self) -> None:
        self.marcada: Segment
        self.desmarcada: Segment
        self.conta25: PricingAccount
        self.conta35: PricingAccount
        self.conta0: PricingAccount
        self.conta_vazia: PricingAccount


async def _cena(db: AsyncSession, dono: User) -> _Cena:
    """Centro de custo (raiz) com duas categorias de venda — uma marcada, outra desmarcada — e
    as contas da Tabela de Preços Contas com Margem mínima 25,00 / 35,00 / 0,00 / vazia."""
    sufixo = uuid.uuid4().hex[:6]
    raiz = Segment(name="Celular M497", slug=f"celular-{sufixo}")
    db.add(raiz)
    await db.flush()
    marcada = Segment(
        name="Marcada M497", slug=f"marcada-{sufixo}", parent_id=raiz.id,
        obedece_margem_minima=True,
    )
    desmarcada = Segment(
        name="Desmarcada M497", slug=f"desmarcada-{sufixo}", parent_id=raiz.id,
        obedece_margem_minima=False,
    )
    db.add_all([marcada, desmarcada])
    await db.flush()

    def conta(nome: str, pct: str | None) -> PricingAccount:
        return PricingAccount(
            user_id=dono.id,
            name=nome,
            platform=PricingPlatform.SHOPEE,
            segment_id=raiz.id,
            margem_minima_pct=None if pct is None else Decimal(pct),
        )

    c = _Cena()
    c.marcada, c.desmarcada = marcada, desmarcada
    c.conta25 = conta("Shopee 25 M497", "25.00")
    c.conta35 = conta("Shopee 35 M497", "35.00")
    c.conta0 = conta("Shopee 0 M497", "0.00")
    c.conta_vazia = conta("Shopee vazia M497", None)
    db.add_all([c.conta25, c.conta35, c.conta0, c.conta_vazia])
    await db.commit()
    return c


async def _linha(
    db: AsyncSession,
    *,
    pedido: str,
    margem: float | None,
    segmento: object = None,
    conta: object = None,
    minima_antiga: float | None = 0.09,
    sku: str | None = None,
    status: str | None = None,
    aprovado_por: uuid.UUID | None = None,
    situacao: str = "6",
    plataforma: str = "ml",
    custo: float | None = None,
    item_index: int = 0,
    bling_id: int | None = None,
) -> str:
    """Uma linha em bling_orders + a linha-item da cópia verificar_margem (mesmo id).

    `margem` = marketplace_margem em FRAÇÃO (a margem oficial de ML); `minima_antiga` = a mínima
    de antes (produto/categoria/Queima/9%) que a view gravou na cópia."""
    await db.merge(SituacaoBling(id=6, nome="Em aberto"))
    await db.merge(SituacaoBling(id=83955, nome="Aguardando Cancelamento"))
    sku = sku or f"sku-{pedido}-{item_index}"
    order = BlingOrder(
        bling_id=bling_id or int(pedido),
        numero=pedido,
        item_codigo=sku,
        item_index=item_index,
        situacao=situacao,
        status=status,
        aprovado_por=aprovado_por,
    )
    db.add(order)
    await db.commit()
    await db.refresh(order)
    await db.execute(
        text(
            """
            INSERT INTO verificar_margem (
                bling_order_item_id, pedido_bling, bling_id, sku, produto,
                situacao, situacao_nome, plataforma_bling, loja_nome,
                item_proportion, bling_status_margem, aprovado_por,
                marketplace_margem, margem_minima,
                pricing_leaf_segment_id, pricing_account_id,
                bling_valorbase_item, bling_custo_produtos, data
            ) VALUES (
                :id, :pedido, :bling_id, :sku, 'Produto M497',
                :situacao, :situacao_nome, :plataforma, 'Loja M497',
                1, :status, :aprovado_por,
                :margem, :minima,
                :leaf, :conta,
                :valorbase, :custo, :data
            )
            """
        ),
        {
            "id": str(order.id),
            "pedido": pedido,
            "bling_id": order.bling_id,
            "sku": sku,
            "situacao": situacao,
            "situacao_nome": (
                "Aguardando Cancelamento" if situacao == "83955" else "Em aberto"
            ),
            "plataforma": plataforma,
            "status": status,
            "aprovado_por": None if aprovado_por is None else str(aprovado_por),
            "margem": margem,
            "minima": minima_antiga,
            "leaf": None if segmento is None else str(segmento),
            "conta": None if conta is None else str(conta),
            "valorbase": 100 if custo is not None else None,
            "custo": custo,
            # Pedido recente (a triagem e o Informar só olham os últimos 30 dias).
            "data": datetime.now(UTC),
        },
    )
    await db.commit()
    return str(order.id)


async def test_lista_e_excel_usam_a_minima_da_conta_e_da_categoria(
    client, db: AsyncSession, make_user, auth_as
):
    from openpyxl import load_workbook

    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    c = await _cena(db, user)
    # Condição de venda do PRODUTO (M-499: a do segmento saiu), vigente no dia do pedido:
    # sem piso aprova tudo; com piso -5%.
    hoje = datetime.now(UTC).date()
    vigente = {"pedido_de": hoje - timedelta(days=2), "pedido_ate": hoje + timedelta(days=2)}
    db.add_all(
        [
            ProdutoCondicaoEspecial(sku_base="cond-livre-1", **vigente),
            ProdutoCondicaoEspecial(sku_base="cond-piso-1", piso=Decimal("-0.05"), **vigente),
            ProdutoCondicaoEspecial(sku_base="cond-piso-2", piso=Decimal("-0.05"), **vigente),
        ]
    )
    await db.commit()
    marc, desm = c.marcada.id, c.desmarcada.id

    # (a) conta 25,00: 24,903% é margem baixa; 25,005% libera.
    await _linha(db, pedido="312465", margem=0.24903, segmento=marc, conta=c.conta25.id)
    await _linha(db, pedido="312031", margem=0.25005, segmento=marc, conta=c.conta25.id)
    # (b) categoria desmarcada, com e sem conta: 0% libera; -0,1% fica Pendente.
    await _linha(db, pedido="312101", margem=0.0, segmento=desm)
    await _linha(db, pedido="312102", margem=0.0, segmento=desm, conta=c.conta25.id)
    await _linha(db, pedido="312103", margem=-0.001, segmento=desm)
    await _linha(db, pedido="312104", margem=-0.001, segmento=desm, conta=c.conta25.id)
    # (c) Condição sem piso libera margem negativa; piso -5%: -3% libera, -8% segura.
    await _linha(db, pedido="312201", margem=-0.30, segmento=desm, sku="cond-livre-1")
    await _linha(db, pedido="312202", margem=-0.03, segmento=desm, sku="cond-piso-1")
    await _linha(db, pedido="312203", margem=-0.08, segmento=desm, sku="cond-piso-2")
    # (d) código z (Queima 5%) e produto com mínima própria de 5%, marcada e conta 25,00: 25%.
    await _linha(
        db, pedido="312301", margem=0.20, segmento=marc, conta=c.conta25.id,
        sku="z123.sp", minima_antiga=0.05,
    )
    await _linha(
        db, pedido="312302", margem=0.20, segmento=marc, conta=c.conta25.id,
        sku="b001.12", minima_antiga=0.05,
    )
    # (e) e o resto do caso (c) da regra. M-506 (05/12/2026): não é mais a mínima de antes — a
    # mínima vem vazia, o item ganha um motivo e fica em margem baixa com qualquer margem.
    await _linha(db, pedido="312401", margem=0.10, segmento=marc)  # marcada sem conta
    await _linha(db, pedido="312402", margem=0.08, segmento=marc, conta=c.conta_vazia.id)
    await _linha(db, pedido="312403", margem=0.10, conta=c.conta25.id)  # sem categoria
    await _linha(  # categoria apagada
        db, pedido="312404", margem=0.10, segmento=uuid.uuid4(), conta=c.conta25.id
    )
    await _linha(  # conta apagada
        db, pedido="312405", margem=0.10, segmento=marc, conta=uuid.uuid4()
    )
    # Conta com 0,00: mínima 0 (número, não vazio — vazio cairia nos 9%).
    await _linha(db, pedido="312406", margem=0.05, segmento=marc, conta=c.conta0.id)
    # (h) kit: mínima 25%.
    await _linha(
        db, pedido="312571", margem=0.20, segmento=marc, conta=c.conta25.id,
        sku="dg019.ra+a020.ra",
    )
    # (j) conta 35,00: 34,6% é margem baixa (antes, contra 9%, não era).
    await _linha(db, pedido="312433", margem=0.346, segmento=marc, conta=c.conta35.id)
    # (f) decisão gravada (Aprovado, ou Reprovado por uma pessoa) não reabre.
    await _linha(
        db, pedido="312501", margem=0.10, segmento=marc, conta=c.conta25.id,
        status="Aprovado", aprovado_por=user.id,
    )
    await _linha(
        db, pedido="312502", margem=0.10, segmento=marc, conta=c.conta25.id,
        status="Reprovado", aprovado_por=user.id,
    )

    resp = await client.get("/api/margens/marketplace?situacao=all&limit=500")
    assert resp.status_code == 200
    linhas = {it["pedido_bling"]: it for it in resp.json()["items"]}

    esperado = {
        "312465": (0.25, True, "Pendente"),
        "312031": (0.25, False, "Aprovado"),
        "312101": (0.0, False, "Aprovado"),
        "312102": (0.0, False, "Aprovado"),
        "312103": (0.0, True, "Pendente"),
        "312104": (0.0, True, "Pendente"),
        "312201": (0.0, False, "Aprovado"),
        "312202": (0.0, False, "Aprovado"),
        "312203": (0.0, True, "Pendente"),
        "312301": (0.25, True, "Pendente"),
        "312302": (0.25, True, "Pendente"),
        # M-506: mínima vazia (None), margem baixa e Pendente, com o motivo.
        "312401": (None, True, "Pendente"),
        "312402": (None, True, "Pendente"),
        "312403": (None, True, "Pendente"),
        "312404": (None, True, "Pendente"),
        "312405": (None, True, "Pendente"),
        "312406": (0.0, False, "Aprovado"),
        "312571": (0.25, True, "Pendente"),
        "312433": (0.35, True, "Pendente"),
        "312501": (0.25, True, "Aprovado"),
        "312502": (0.25, True, "Reprovado"),
    }
    for pedido, (minima, baixa, status) in esperado.items():
        it = linhas[pedido]
        if minima is None:
            assert it["margem_minima"] is None, pedido
            assert it["motivo_sem_minima"] is not None, pedido
        else:
            assert it["margem_minima"] is not None, pedido
            assert it["margem_minima"] == pytest.approx(minima), pedido
            assert it["motivo_sem_minima"] is None, pedido
        assert it["attention_margem"] is baixa, pedido
        assert it["status"] == status, pedido
    # M-506: o motivo de cada item do antigo caso (c).
    assert {p: linhas[p]["motivo_sem_minima"]["codigo"] for p in (
        "312401", "312402", "312403", "312404", "312405"
    )} == {
        "312401": "sem_conta",
        "312402": "sem_minima",
        "312403": "sem_categoria",
        "312404": "sem_categoria",
        "312405": "sem_conta",
    }
    assert linhas["312201"]["data_especial"] is True
    assert linhas["312202"]["data_especial"] is True
    assert linhas["312203"]["data_especial"] is False

    # Filtro "margem baixa" na aba Pendentes: decididas ficam de fora.
    resp = await client.get(
        "/api/margens/marketplace?situacao=all&attention_type=margem&status=Pendente&limit=500"
    )
    assert {it["pedido_bling"] for it in resp.json()["items"]} == {
        p for p, (_, baixa, status) in esperado.items() if baixa and status == "Pendente"
    }

    # Excel: mínima 0 sai como zero por cento, nunca vazia.
    resp = await client.get("/api/margens/marketplace/export.xlsx?situacao=all")
    assert resp.status_code == 200
    planilha = load_workbook(BytesIO(resp.content)).active
    cabecalho, *dados = list(planilha.iter_rows(values_only=True))
    por_pedido = {
        # 17/12 (M-1071): o "Pedido Bling" saiu; sem nº na plataforma vale o nº do pedido
        d["Pedido Marketplace"]: d
        for d in (dict(zip(cabecalho, r, strict=True)) for r in dados)
    }
    assert por_pedido["312101"]["Margem Mínima"] is not None
    assert por_pedido["312101"]["Margem Mínima"] == 0
    assert por_pedido["312465"]["Margem Mínima"] == pytest.approx(0.25)


async def test_saldo_efetivo_categoria_desmarcada_aprova_ate_zero(
    client, db: AsyncSession, make_user, auth_as
):
    """(b) Saldo Efetivo: na categoria desmarcada 0% aprova (mesmo com conta 25,00) e -0,1%
    fica Pendente — nos dois caminhos (saldo manual de ML e lápis que grava no Bling)."""
    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    c = await _cena(db, user)
    desm = c.desmarcada.id

    zero = await _linha(
        db, pedido="312601", margem=None, segmento=desm, conta=c.conta25.id, custo=100
    )
    res = await client.put(f"/api/margens/marketplace/{zero}/saldo-manual", json={"valor": 100})
    assert res.status_code == 200
    assert res.json()["status"] == "Aprovado"
    assert res.json()["margem_minima"] == 0.0

    abaixo = await _linha(db, pedido="312602", margem=None, segmento=desm, custo=100)
    res = await client.put(f"/api/margens/marketplace/{abaixo}/saldo-manual", json={"valor": 99.9})
    assert res.status_code == 200
    assert res.json()["status"] == "Pendente"
    assert res.json()["margem_minima"] == 0.0

    lapis = await _linha(
        db, pedido="312603", margem=None, segmento=desm, conta=c.conta25.id,
        custo=100, plataforma="amazon",
    )
    res = await client.post(
        f"/api/margens/marketplace/{lapis}/sync-saldo-final", json={"valor_base": 99.9}
    )
    assert res.status_code == 200
    assert res.json()["status"] == "Pendente"
    assert res.json()["margem_minima"] == 0.0

    # Categoria marcada com conta 25,00: 20% não passa mais (antes, contra 9%, passava).
    marcada = await _linha(
        db, pedido="312604", margem=None, segmento=c.marcada.id, conta=c.conta25.id,
        custo=100, plataforma="amazon",
    )
    res = await client.post(
        f"/api/margens/marketplace/{marcada}/sync-saldo-final", json={"valor_base": 120}
    )
    assert res.status_code == 200
    assert res.json()["status"] == "Pendente"
    assert res.json()["margem_minima"] == pytest.approx(0.25)


class _FakeBling:
    """Só o que o hold usa (mesmo contrato do fake de test_margem_auto_hold)."""

    def __init__(self) -> None:
        self.put_bodies: dict[int, dict] = {}
        self.situacao_calls: list[tuple[int, int]] = []

    async def get_order(self, bling_id: int) -> dict:
        return {
            "id": bling_id,
            "numero": str(bling_id),
            "observacoes": None,
            "situacao": {"id": 6, "valor": 0},
            "contato": {"id": 1, "nome": "Cliente"},
            "itens": [{"id": 10, "codigo": "sku-1"}],
        }

    async def update_order(self, bling_id: int, body: dict) -> None:
        self.put_bodies[bling_id] = body

    async def update_order_situacao(self, bling_id: int, situacao_id: int) -> None:
        self.situacao_calls.append((bling_id, situacao_id))


async def _pedido_misto(
    db: AsyncSession, c: _Cena, pedido: str, *, situacao: str = "6", status: str | None = None
) -> None:
    """(i) Um item de categoria desmarcada a -2% e outro de conta 35,00 a 40%."""
    await _linha(
        db, pedido=pedido, margem=-0.02, segmento=c.desmarcada.id,
        situacao=situacao, status=status, item_index=0,
    )
    await _linha(
        db, pedido=pedido, margem=0.40, segmento=c.marcada.id, conta=c.conta35.id,
        situacao=situacao, status=status, item_index=1,
    )


async def test_robo_segura_abaixo_de_zero_e_o_recado_diz_minima_zero(
    db: AsyncSession, make_user
):
    from app.services import margem_auto_hold

    dono = await make_user()
    c = await _cena(db, dono)
    await _linha(db, pedido="312801", margem=0.0, segmento=c.desmarcada.id)
    await _linha(db, pedido="312802", margem=-0.001, segmento=c.desmarcada.id, conta=c.conta25.id)
    await _pedido_misto(db, c, "312900")
    fake = _FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res["held"] == 2
    assert sorted(b for b, _ in fake.situacao_calls) == [312802, 312900]
    assert "margem -0,1% abaixo da mínima 0%" in fake.put_bodies[312802]["observacoes"]
    assert "margem -2% abaixo da mínima 0%" in fake.put_bodies[312900]["observacoes"]
    assert 312801 not in fake.put_bodies


async def test_informar_e_painel_citam_a_maior_minima_dos_itens_em_margem_baixa(
    db: AsyncSession, make_user
):
    from app.routers.informar import _pedidos_margem
    from app.services.atendimento.painel import margem_do_pedido
    from app.services.informar import mensagem_margem_pedido

    dono = await make_user()
    c = await _cena(db, dono)
    await _pedido_misto(db, c, "312900")

    pedidos = {p.pedido: p for p in await _pedidos_margem(db)}
    p = pedidos["312900"]
    assert p.minima == 0.0
    assert p.margem == pytest.approx(-2.0)
    assert "Margem: -2% (mínimo 0%)" in mensagem_margem_pedido(p, cabecalho="Margem")

    painel = await margem_do_pedido(db, "312900")
    assert painel is not None
    assert painel["margem_minima"] == 0.0
    assert sorted(i["margem_minima"] for i in painel["itens"]) == [0.0, pytest.approx(0.35)]


async def test_vigia_cita_minima_zero(db: AsyncSession, make_user, robo_margem):
    from app.services import vigia_margem as vm

    await robo_margem()
    agora = datetime(2026, 12, 5, 15, 0, tzinfo=UTC)
    dono = await make_user()
    c = await _cena(db, dono)
    await _pedido_misto(db, c, "312950", situacao="83955", status="Pendente")
    db.add(
        MargemAudit(
            created_at=agora - timedelta(hours=30),
            pedido_bling="312950",
            bling_id="312950",
            acao="situacao",
            valor_antigo="6",
            valor_novo="83955",
            origem="margens_auto",
            mudado_por=None,
        )
    )
    await db.commit()

    await vm.vigia_margem_run(db, agora=agora)

    o = (
        await db.execute(
            select(OuvidoriaOcorrencia).where(
                OuvidoriaOcorrencia.robo_chave == vm.ROBO,
                OuvidoriaOcorrencia.chave == "segurado:312950",
            )
        )
    ).scalar_one()
    assert "margem -2% (mínimo 0%)" in o.detalhe
