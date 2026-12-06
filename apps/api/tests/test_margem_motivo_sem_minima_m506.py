"""M-506 (05/12/2026): item da Margem sem margem mínima por falta de categoria de venda, de conta
ou de Margem mínima na conta não é liberado e informa o motivo.

O dono: item sem conta, ou conta sem mínimo preenchido, "Não liberar e informar o porquê não está
liberando"; e "todos os produtos deverão estar com categoria de venda, centro de custo correto".

A regra (routers/margens._MOTIVO_SEM_MINIMA_SQL e _ATTENTION_MARGEM_SQL), o primeiro que valer:
  sem_categoria — sem categoria de venda (ou a categoria foi apagada);
  sem_conta     — categoria marcada ("Obedece a margem mínima") e sem conta (ou conta apagada);
  sem_minima    — categoria marcada, conta achada e a Margem mínima da conta vazia.
Categoria desmarcada nunca tem motivo (mínima 0). O item com motivo tem a mínima VAZIA (a mínima
de antes, verificar_margem.margem_minima, não decide mais) e é margem baixa com qualquer margem,
inclusive vazia: a linha fica Pendente, o robô segura, a reavaliação não solta e o Saldo Efetivo
não aprova. A Condição de venda do produto suspende o ramo (sem piso libera; com piso, margem
vazia ou abaixo do piso segura; vencida segura). Linha com decisão gravada não muda.

Frases (recado das Observações, Threema, Informar, Vigia, painel do Atendimento e API):
  "produto <SKU> sem categoria de venda na tela Vendas"
  "loja <Conta da tela> sem conta ligada em Vendas › Contas para a categoria
   <centro de custo> › <categoria>"
  "conta <Conta da tela> (<centro de custo>) sem Margem mínima em Vendas › Contas"
Testes (a) a (f) do pedido; o (g) é a leitura na produção.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BlingOrder,
    OuvidoriaOcorrencia,
    PricingAccount,
    ProdutoCondicaoEspecial,
    Segment,
    SituacaoBling,
    User,
)

pytestmark = pytest.mark.asyncio

HOJE = date(2026, 12, 5)

FRASE_SEM_CONTA = (
    "loja venda presencial sem conta ligada em Vendas › Contas para a categoria "
    "Celular › robusto"
)
FRASE_SEM_MINIMA = "conta Temu Eron (Mala) sem Margem mínima em Vendas › Contas"


def _frase_sem_categoria(sku: str) -> str:
    return f"produto {sku} sem categoria de venda na tela Vendas"


def _margem_permissions() -> dict:
    return {"margem": {"view": True, "edit": True, "delete": False}}


async def _linha(
    db: AsyncSession,
    *,
    pedido: str,
    margem: float | None,
    categoria: object = None,
    conta: object = None,
    conta_nome: str | None = None,
    listing_type: str | None = None,
    loja: str = "venda presencial",
    sku: str | None = None,
    status: str | None = None,
    aprovado_por: uuid.UUID | None = None,
    situacao: str = "6",
    plataforma: str = "ml",
    custo: float | None = None,
    valorbase: float | None = None,
    item_index: int = 0,
) -> str:
    """Uma linha em bling_orders + a linha-item da cópia verificar_margem (mesmo id).

    `margem` = marketplace_margem em FRAÇÃO (a margem oficial do ML); a mínima de antes da cópia
    (margem_minima) fica sempre em 9% — para provar que ela não decide mais nada."""
    await db.merge(SituacaoBling(id=6, nome="Em aberto"))
    await db.merge(SituacaoBling(id=83955, nome="Aguardando Cancelamento"))
    sku = sku or f"sku-{pedido}-{item_index}"
    order = BlingOrder(
        bling_id=int(pedido),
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
                pricing_account_name, pricing_account_listing_type,
                bling_valorbase_item, bling_custo_produtos, data
            ) VALUES (
                :id, :pedido, :bling_id, :sku, 'Produto M506',
                :situacao, :situacao_nome, :plataforma, :loja,
                1, :status, :aprovado_por,
                :margem, 0.09,
                :categoria, :conta,
                :conta_nome, :listing_type,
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
            "loja": loja,
            "status": status,
            "aprovado_por": None if aprovado_por is None else str(aprovado_por),
            "margem": margem,
            "categoria": None if categoria is None else str(categoria),
            "conta": None if conta is None else str(conta),
            "conta_nome": conta_nome,
            "listing_type": listing_type,
            "valorbase": valorbase,
            "custo": custo,
            # Pedido recente (a triagem e o Informar só olham os últimos 30 dias).
            "data": datetime.now(UTC),
        },
    )
    await db.commit()
    return str(order.id)


class _FakeBling:
    """Só o que o hold e a reavaliação usam (mesmo contrato do fake de test_margem_auto_hold)."""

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


def _threema_fake(monkeypatch) -> list[str]:
    from app.services import threema

    enviados: list[str] = []

    class _FakeThreema:
        def __init__(self, *a: object, **k: object) -> None: ...

        async def send_to_all(self, msg: str, recipients: list[str]) -> dict:
            enviados.append(msg)
            return {"sent": list(recipients), "failed": []}

    monkeypatch.setattr(threema, "ThreemaClient", _FakeThreema)
    return enviados


def _linha_margem(msg: str) -> str:
    return next(linha for linha in msg.splitlines() if linha.startswith("Margem: "))


async def _item_sem_minima(
    db: AsyncSession, categoria_de_venda, motivo: str, *, pedido: str, alta: bool
) -> tuple[str, str]:
    """O item do motivo pedido, com margem alta (44%, ML) ou vazia (Amazon sem custo: a margem
    oficial fica vazia e nenhum gatilho de saldo dispara). Devolve (código, frase)."""
    margem = 0.44 if alta else None
    plataforma = "ml" if alta else "amazon"
    if motivo == "sem_categoria":
        sku = f"dg017.pi-{pedido}"
        await _linha(db, pedido=pedido, margem=margem, sku=sku, plataforma=plataforma)
        return motivo, _frase_sem_categoria(sku)
    if motivo == "sem_conta":
        cat = await categoria_de_venda(
            centro="Celular", categoria="robusto", conta=None, minima_pct=None
        )
        await _linha(
            db, pedido=pedido, margem=margem, categoria=cat.categoria_id, plataforma=plataforma
        )
        return motivo, FRASE_SEM_CONTA
    cat = await categoria_de_venda(
        centro="Mala", categoria="Acessórios", conta="Temu Eron", minima_pct=None
    )
    await _linha(
        db,
        pedido=pedido,
        margem=margem,
        categoria=cat.categoria_id,
        conta=cat.conta_id,
        conta_nome="Temu Eron",
        loja="Temu Eron",
        plataforma=plataforma,
    )
    return motivo, FRASE_SEM_MINIMA


_CASOS = [
    (motivo, alta)
    for motivo in ("sem_categoria", "sem_conta", "sem_minima")
    for alta in (True, False)
]


# ── (a) cada motivo, com margem alta e com margem vazia ──────────────────────────────────────


@pytest.mark.parametrize(("motivo", "alta"), _CASOS)
async def test_item_sem_minima_nao_e_liberado_e_diz_o_porque(
    motivo: str,
    alta: bool,
    client,
    db: AsyncSession,
    make_user,
    auth_as,
    robo_margem,
    categoria_de_venda,
    monkeypatch,
):
    from openpyxl import load_workbook

    from app.routers.informar import _pedidos_margem
    from app.services import margem_auto_hold
    from app.services import vigia_margem as vm
    from app.services.atendimento.painel import margem_do_pedido
    from app.services.informar import mensagem_margem_pedido

    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    await robo_margem(lista="AAAA1111")
    enviados = _threema_fake(monkeypatch)
    pedido = "320001"
    codigo, frase = await _item_sem_minima(
        db, categoria_de_venda, motivo, pedido=pedido, alta=alta
    )
    numero = "44%" if alta else "em branco"

    # API da Margem: Pendente, margem baixa, mínima vazia e o motivo.
    resp = await client.get("/api/margens/marketplace?situacao=all&limit=500")
    assert resp.status_code == 200
    (it,) = [i for i in resp.json()["items"] if i["pedido_bling"] == pedido]
    assert it["status"] == "Pendente"
    assert it["attention_margem"] is True
    assert it["margem_minima"] is None
    assert it["motivo_sem_minima"] == {"codigo": codigo, "frase": frase}
    resp = await client.get(
        "/api/margens/marketplace?situacao=all&attention_type=margem&status=Pendente&limit=500"
    )
    assert pedido in {i["pedido_bling"] for i in resp.json()["items"]}

    # Excel abre, sem "None" nem "NaN"; na Margem Mínima, o texto curto do motivo (M-535),
    # o mesmo da coluna Mínima da tela, como texto simples e sem cor.
    resp = await client.get("/api/margens/marketplace/export.xlsx?situacao=all")
    assert resp.status_code == 200
    planilha = load_workbook(BytesIO(resp.content)).active
    cabecalho, *dados = list(planilha.iter_rows(values_only=True))
    (linha,) = [dict(zip(cabecalho, r, strict=True)) for r in dados]
    assert linha["Margem Mínima"] == {
        "sem_categoria": "sem categoria",
        "sem_conta": "sem conta",
        "sem_minima": "sem mínima",
    }[codigo]
    col = cabecalho.index("Margem Mínima") + 1
    celula = planilha.cell(row=2, column=col)
    assert celula.data_type == "s"  # texto simples, não número
    assert not {"None", "NaN", "nan"} & {str(v) for v in linha.values() if v is not None}

    # Painel do Atendimento: acusa e a frase vai no lugar do número.
    painel = await margem_do_pedido(db, pedido)
    assert painel is not None
    assert painel["abaixo_da_minima"] is True
    assert painel["margem_minima"] is None
    assert painel["motivos_sem_minima"] == [frase]
    assert painel["itens"][0]["motivo_sem_minima"] == {"codigo": codigo, "frase": frase}
    assert painel["itens"][0]["abaixo_da_minima"] is True

    # Informar: "Margem: X (frase)".
    (p,) = [p for p in await _pedidos_margem(db) if p.pedido == pedido]
    assert _linha_margem(mensagem_margem_pedido(p, cabecalho="Margem")) == (
        f"Margem: {numero} ({frase})"
    )

    # Robô segura: recado nas Observações e a pergunta no Threema.
    fake = _FakeBling()
    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)
    assert res["held"] == 1
    assert fake.situacao_calls == [(int(pedido), 83955)]
    assert (
        f"pedido segurado para análise (margem {numero}; {frase})"
        in fake.put_bodies[int(pedido)]["observacoes"]
    )
    (msg,) = [m for m in enviados if m.startswith("DaVinci — Margem: pedido segurado")]
    assert _linha_margem(msg) == f"Margem: {numero} ({frase})"
    resp = await client.get("/api/margens/marketplace?situacao=all&limit=500")
    (it,) = [i for i in resp.json()["items"] if i["pedido_bling"] == pedido]
    assert it["status"] == "Pendente"

    # Vigia (segurado sem decisão): "margem X (frase)".
    depois = datetime.now(UTC) + timedelta(days=2)
    await vm.vigia_margem_run(db, agora=depois)
    o = (
        await db.execute(
            select(OuvidoriaOcorrencia).where(
                OuvidoriaOcorrencia.robo_chave == vm.ROBO,
                OuvidoriaOcorrencia.chave == f"segurado:{pedido}",
            )
        )
    ).scalar_one()
    assert f"margem {numero} ({frase})" in o.detalhe

    # Reavaliação não solta: continua margem baixa (alta) ou sem margem conhecida (vazia).
    async def _sem_refetch(session: AsyncSession, bling_id: int) -> None:
        return None

    monkeypatch.setattr(margem_auto_hold, "_atualizar_financeiro", _sem_refetch)
    res = await margem_auto_hold.reavaliar_reprovados(db, client=fake, hoje=HOJE, agora=depois)
    assert res["avaliados"] == 1
    assert res["liberados"] == 0
    assert res["ainda_baixa" if alta else "sem_margem"] == 1
    assert fake.situacao_calls == [(int(pedido), 83955)]
    status = (
        await db.execute(
            text("SELECT DISTINCT status FROM bling_orders WHERE numero = :n"), {"n": pedido}
        )
    ).scalar_one()
    assert status == "Pendente"


@pytest.mark.parametrize(("motivo", "alta"), _CASOS)
async def test_saldo_efetivo_nao_aprova_item_sem_minima(
    motivo: str, alta: bool, client, db: AsyncSession, make_user, auth_as, categoria_de_venda
):
    """Os dois caminhos do Saldo Efetivo (lápis que grava no Bling e saldo manual de ML): com
    motivo, nenhuma margem aprova — nem 100%, nem vazia."""
    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    codigo, frase = await _item_sem_minima(
        db, categoria_de_venda, motivo, pedido="320101", alta=False
    )
    await db.execute(
        text(
            "UPDATE verificar_margem SET bling_custo_produtos = :c, marketplace_margem = NULL"
        ),
        {"c": 100 if alta else None},
    )
    await db.commit()
    item = (await db.execute(text("SELECT bling_order_item_id FROM verificar_margem"))).scalar_one()

    # Lápis (Amazon): margem recalculada 100% — ou vazia, sem custo.
    res = await client.post(
        f"/api/margens/marketplace/{item}/sync-saldo-final", json={"valor_base": 200}
    )
    assert res.status_code == 200
    corpo = res.json()
    assert corpo["status"] == "Pendente"
    assert corpo["margem_minima"] is None
    assert corpo["motivo_sem_minima"] == {"codigo": codigo, "frase": frase}
    assert (corpo["margem"] == pytest.approx(1.0)) if alta else (corpo["margem"] is None)

    # Saldo manual (ML).
    await db.execute(text("UPDATE verificar_margem SET plataforma_bling = 'ml'"))
    await db.commit()
    res = await client.put(f"/api/margens/marketplace/{item}/saldo-manual", json={"valor": 200})
    assert res.status_code == 200
    corpo = res.json()
    assert corpo["status"] == "Pendente"
    assert corpo["margem_minima"] is None
    assert corpo["motivo_sem_minima"] == {"codigo": codigo, "frase": frase}

    status = (
        await db.execute(text("SELECT DISTINCT status FROM bling_orders WHERE numero = '320101'"))
    ).scalar_one()
    assert status == "Pendente"


async def test_categoria_ou_conta_apagada_vale_como_vazia_e_conta_da_tela_com_o_tipo(
    client, db: AsyncSession, make_user, auth_as, categoria_de_venda
):
    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    apagada = await categoria_de_venda(centro="Eletro", categoria="Airfryer", minima_pct="20.00")
    viva = await categoria_de_venda(centro="Eletro", categoria="Panela", minima_pct=None)
    conta_apagada = await categoria_de_venda(
        centro="Eletro", categoria="Fogão", conta="Shopee Some", minima_pct="20.00"
    )
    await _linha(
        db, pedido="320201", margem=0.40, categoria=apagada.categoria_id, sku="uaf001m1",
        loja="Shopee Atlas",
    )
    await _linha(
        db, pedido="320202", margem=0.40, categoria=conta_apagada.categoria_id,
        conta=conta_apagada.conta_id, loja="Shopee Fiore",
    )
    # Conta da tela com o tipo do anúncio (a mesma da coluna Conta e do Excel).
    await _linha(
        db, pedido="320203", margem=0.40, categoria=viva.categoria_id, conta=viva.conta_id,
        conta_nome="Mercado Livre Kia", listing_type="Premium", loja="ML Kia",
    )
    # Apaga uma categoria e a conta da outra (a conta é do centro de custo, não da categoria).
    await db.execute(delete(Segment).where(Segment.id == apagada.categoria_id))
    await db.execute(delete(PricingAccount).where(PricingAccount.id == conta_apagada.conta_id))
    await db.commit()

    resp = await client.get("/api/margens/marketplace?situacao=all&limit=500")
    linhas = {i["pedido_bling"]: i for i in resp.json()["items"]}
    assert linhas["320201"]["motivo_sem_minima"] == {
        "codigo": "sem_categoria",
        "frase": "produto uaf001m1 sem categoria de venda na tela Vendas",
    }
    assert linhas["320202"]["motivo_sem_minima"] == {
        "codigo": "sem_conta",
        "frase": "loja Shopee Fiore sem conta ligada em Vendas › Contas para a "
        "categoria Eletro › Fogão",
    }
    assert linhas["320203"]["motivo_sem_minima"] == {
        "codigo": "sem_minima",
        "frase": "conta Mercado Livre Kia premium (Eletro) sem Margem mínima em Vendas › "
        "Contas",
    }
    for p in ("320201", "320202", "320203"):
        assert linhas[p]["status"] == "Pendente", p
        assert linhas[p]["margem_minima"] is None, p


async def test_ml_aguardando_repasse_com_motivo_tambem_e_segurado(
    db: AsyncSession, categoria_de_venda
):
    """ML com o repasse ainda por vir (linha só "aguardando saldo", que o robô não segura) e sem
    conta: o motivo segura, com a margem em branco no recado."""
    from app.services import margem_auto_hold

    cat = await categoria_de_venda(conta=None, minima_pct=None)
    await _linha(
        db, pedido="320301", margem=None, categoria=cat.categoria_id, valorbase=150, custo=100
    )
    # E um ML só aguardando, com mínima: continua sem hold (regra de 01/09).
    ok = await categoria_de_venda(centro="Celular", categoria="básico", minima_pct="10.00")
    await _linha(
        db, pedido="320302", margem=None, categoria=ok.categoria_id, conta=ok.conta_id,
        valorbase=150, custo=100,
    )
    fake = _FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res["held"] == 1
    assert fake.situacao_calls == [(320301, 83955)]
    assert (
        f"pedido segurado para análise (margem em branco; {FRASE_SEM_CONTA})"
        in fake.put_bodies[320301]["observacoes"]
    )


# ── (b) categoria desmarcada sem conta e (d) conta com Margem mínima 0,00 ───────────────────


async def test_desmarcada_sem_conta_e_conta_zero_nao_tem_motivo(
    client, db: AsyncSession, make_user, auth_as, categoria_de_venda
):
    from app.services import margem_auto_hold

    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    desmarcada = await categoria_de_venda(obedece=False, conta=None, minima_pct=None)
    zero = await categoria_de_venda(categoria="básico", minima_pct="0.00")
    await _linha(db, pedido="320401", margem=0.10, categoria=desmarcada.categoria_id)
    await _linha(
        db, pedido="320402", margem=0.05, categoria=zero.categoria_id, conta=zero.conta_id
    )

    resp = await client.get("/api/margens/marketplace?situacao=all&limit=500")
    linhas = {i["pedido_bling"]: i for i in resp.json()["items"]}
    for p in ("320401", "320402"):
        assert linhas[p]["motivo_sem_minima"] is None, p
        assert linhas[p]["margem_minima"] == 0.0, p
        assert linhas[p]["attention_margem"] is False, p
        assert linhas[p]["status"] == "Aprovado", p

    fake = _FakeBling()
    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)
    assert res["held"] == 0
    assert fake.situacao_calls == []


# ── (c) item sem conta com Condição de venda do produto ──────────────────────────────────────


async def test_condicao_de_venda_sem_piso_libera_com_piso_ou_vencida_segura(
    client, db: AsyncSession, make_user, auth_as, categoria_de_venda
):
    from app.services import margem_auto_hold

    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    cat = await categoria_de_venda(conta=None, minima_pct=None)
    hoje = datetime.now(UTC).date()
    vigente = {"pedido_de": hoje - timedelta(days=2), "pedido_ate": hoje + timedelta(days=2)}
    db.add_all(
        [
            ProdutoCondicaoEspecial(sku_base="m506-livre", **vigente),
            ProdutoCondicaoEspecial(sku_base="m506-piso", piso=Decimal("0.10"), **vigente),
            ProdutoCondicaoEspecial(sku_base="m506-piso-vazia", piso=Decimal("0.10"), **vigente),
            ProdutoCondicaoEspecial(
                sku_base="m506-vencida",
                pedido_de=hoje - timedelta(days=10),
                pedido_ate=hoje - timedelta(days=3),
            ),
        ]
    )
    await db.commit()
    leaf = cat.categoria_id
    await _linha(db, pedido="320501", margem=0.05, categoria=leaf, sku="m506-livre")
    await _linha(db, pedido="320502", margem=0.05, categoria=leaf, sku="m506-piso")
    await _linha(
        db, pedido="320503", margem=None, categoria=leaf, sku="m506-piso-vazia",
        plataforma="amazon",
    )
    await _linha(db, pedido="320504", margem=0.44, categoria=leaf, sku="m506-vencida")
    # Com piso e margem acima dele: a Condição libera também.
    db.add(ProdutoCondicaoEspecial(sku_base="m506-piso-ok", piso=Decimal("0.10"), **vigente))
    await db.commit()
    await _linha(db, pedido="320505", margem=0.12, categoria=leaf, sku="m506-piso-ok")

    resp = await client.get("/api/margens/marketplace?situacao=all&limit=500")
    linhas = {i["pedido_bling"]: i for i in resp.json()["items"]}
    esperado = {
        "320501": (False, "Aprovado", True),
        "320502": (True, "Pendente", False),
        "320503": (True, "Pendente", False),
        "320504": (True, "Pendente", False),
        "320505": (False, "Aprovado", True),
    }
    for p, (baixa, status, especial) in esperado.items():
        it = linhas[p]
        assert it["attention_margem"] is baixa, p
        assert it["status"] == status, p
        assert it["data_especial"] is especial, p
        # O motivo continua vindo, mesmo com a Condição liberando.
        assert it["motivo_sem_minima"] == {"codigo": "sem_conta", "frase": FRASE_SEM_CONTA}, p

    fake = _FakeBling()
    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)
    assert res["held"] == 3
    assert sorted(b for b, _ in fake.situacao_calls) == [320502, 320503, 320504]


# ── (e) linha com decisão gravada, sem conta ─────────────────────────────────────────────────


async def test_decisao_gravada_nao_muda_nem_e_segurada_de_novo(
    client, db: AsyncSession, make_user, auth_as, categoria_de_venda
):
    from app.services import margem_auto_hold

    user: User = await make_user(permissions=_margem_permissions())
    auth_as(user)
    cat = await categoria_de_venda(conta=None, minima_pct=None)
    leaf = cat.categoria_id
    await _linha(
        db, pedido="320601", margem=0.44, categoria=leaf, status="Aprovado", aprovado_por=user.id
    )
    await _linha(
        db, pedido="320602", margem=0.44, categoria=leaf, status="Reprovado", aprovado_por=user.id
    )
    # Já segurado pelo robô (83955 + 'Pendente'): não é segurado de novo.
    await _linha(
        db, pedido="320603", margem=0.44, categoria=leaf, status="Pendente", situacao="83955"
    )

    resp = await client.get("/api/margens/marketplace?situacao=all&limit=500")
    linhas = {i["pedido_bling"]: i for i in resp.json()["items"]}
    assert linhas["320601"]["status"] == "Aprovado"
    assert linhas["320602"]["status"] == "Reprovado"
    assert linhas["320603"]["status"] == "Pendente"
    for p in ("320601", "320602", "320603"):
        assert linhas[p]["motivo_sem_minima"] == {"codigo": "sem_conta", "frase": FRASE_SEM_CONTA}

    fake = _FakeBling()
    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)
    assert res["held"] == 0
    assert fake.situacao_calls == []
    assert fake.put_bodies == {}


# ── (f) item sem conta + item abaixo da mínima; dois itens com o mesmo motivo ────────────────


async def test_texto_de_margem_e_depois_o_motivo_sem_repetir(
    db: AsyncSession, robo_margem, categoria_de_venda, monkeypatch
):
    from app.routers.informar import _pedidos_margem
    from app.services import margem_auto_hold
    from app.services import vigia_margem as vm
    from app.services.atendimento.painel import margem_do_pedido
    from app.services.informar import mensagem_margem_pedido

    await robo_margem(lista="AAAA1111")
    enviados = _threema_fake(monkeypatch)
    sem_conta = await categoria_de_venda(conta=None, minima_pct=None)
    conta25 = await categoria_de_venda(categoria="básico", conta="Shopee 25", minima_pct="25.00")

    # 320701: um item sem conta (44%) e outro abaixo da mínima (20% < 25%).
    await _linha(
        db, pedido="320701", margem=0.44, categoria=sem_conta.categoria_id, item_index=0
    )
    await _linha(
        db, pedido="320701", margem=0.20, categoria=conta25.categoria_id,
        conta=conta25.conta_id, conta_nome="Shopee 25", item_index=1,
    )
    # 320702: dois itens com o mesmo motivo — a frase uma vez só.
    await _linha(
        db, pedido="320702", margem=0.44, categoria=sem_conta.categoria_id, item_index=0
    )
    await _linha(
        db, pedido="320702", margem=0.30, categoria=sem_conta.categoria_id, item_index=1
    )

    pedidos = {p.pedido: p for p in await _pedidos_margem(db)}
    assert _linha_margem(mensagem_margem_pedido(pedidos["320701"], cabecalho="M")) == (
        f"Margem: 20% (mínimo 25%; {FRASE_SEM_CONTA})"
    )
    assert _linha_margem(mensagem_margem_pedido(pedidos["320702"], cabecalho="M")) == (
        f"Margem: 30% ({FRASE_SEM_CONTA})"
    )

    painel = await margem_do_pedido(db, "320701")
    assert painel is not None
    assert painel["margem_minima"] == pytest.approx(0.25)
    assert painel["abaixo_da_minima"] is True
    assert painel["motivos_sem_minima"] == [FRASE_SEM_CONTA]
    painel = await margem_do_pedido(db, "320702")
    assert painel is not None
    assert painel["margem_minima"] is None
    assert painel["motivos_sem_minima"] == [FRASE_SEM_CONTA]

    fake = _FakeBling()
    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)
    assert res["held"] == 2
    obs1 = fake.put_bodies[320701]["observacoes"]
    assert f"(margem 20% abaixo da mínima 25%; {FRASE_SEM_CONTA})" in obs1
    obs2 = fake.put_bodies[320702]["observacoes"]
    assert f"(margem 30%; {FRASE_SEM_CONTA})" in obs2
    assert obs2.count(FRASE_SEM_CONTA) == 1
    por_pedido = {
        next(linha for linha in m.splitlines() if linha.startswith("Pedido ")).split()[1]: m
        for m in enviados
        if m.startswith("DaVinci — Margem: pedido segurado")
    }
    assert _linha_margem(por_pedido["320701"]) == (
        f"Margem: 20% (mínimo 25%; {FRASE_SEM_CONTA})"
    )
    assert _linha_margem(por_pedido["320702"]) == f"Margem: 30% ({FRASE_SEM_CONTA})"

    await vm.vigia_margem_run(db, agora=datetime.now(UTC) + timedelta(days=2))
    detalhes = {
        o.chave: o.detalhe
        for o in (
            await db.execute(
                select(OuvidoriaOcorrencia).where(OuvidoriaOcorrencia.robo_chave == vm.ROBO)
            )
        ).scalars()
    }
    assert f"margem 20% (mínimo 25%; {FRASE_SEM_CONTA})" in detalhes["segurado:320701"]
    assert f"margem 30% ({FRASE_SEM_CONTA})" in detalhes["segurado:320702"]
    assert detalhes["segurado:320702"].count(FRASE_SEM_CONTA) == 1


async def test_mensagem_do_threema_com_margem_vazia_e_frases_repetidas():
    """O texto do Threema/Informar sem banco: margem vazia vira "em branco", frase repetida sai
    uma vez, e sem frase nada muda (sem número continua sem a linha)."""
    from app.services.informar import MargemPedido, mensagem_margem_pedido

    p = MargemPedido(
        pedido="1",
        loja="ml X",
        motivo="margem abaixo do mínimo",
        frases_sem_minima=(FRASE_SEM_CONTA, FRASE_SEM_CONTA, " ", FRASE_SEM_MINIMA),
    )
    assert _linha_margem(mensagem_margem_pedido(p, cabecalho="M")) == (
        f"Margem: em branco ({FRASE_SEM_CONTA}; {FRASE_SEM_MINIMA})"
    )
    sem = MargemPedido(pedido="2", loja="", motivo="saldo divergente", minima=10.0)
    assert "Margem:" not in mensagem_margem_pedido(sem, cabecalho="M")
    com = MargemPedido(pedido="3", loja="", motivo="x", margem=5.0, minima=10.0)
    assert _linha_margem(mensagem_margem_pedido(com, cabecalho="M")) == "Margem: 5% (mínimo 10%)"


# ── Revisão da M-506 (05/12/2026): defeitos achados e consertados ────────────────────────────


def _por_pedido(enviados: list[str]) -> dict[str, str]:
    """As mensagens do Threema "pedido segurado", pelo número do pedido."""
    return {
        next(linha for linha in m.splitlines() if linha.startswith("Pedido ")).split()[1]: m
        for m in enviados
        if m.startswith("DaVinci — Margem: pedido segurado")
    }


async def _detalhes_do_vigia(db: AsyncSession) -> dict[str, str]:
    from app.services import vigia_margem as vm

    await vm.vigia_margem_run(db, agora=datetime.now(UTC) + timedelta(days=2))
    return {
        o.chave: o.detalhe
        for o in (
            await db.execute(
                select(OuvidoriaOcorrencia).where(OuvidoriaOcorrencia.robo_chave == vm.ROBO)
            )
        ).scalars()
    }


async def _status_no_bling_orders(db: AsyncSession, pedido: str) -> tuple:
    return tuple(
        (
            await db.execute(
                text(
                    "SELECT DISTINCT status, aprovado_por FROM bling_orders WHERE numero = :n"
                ),
                {"n": pedido},
            )
        ).one()
    )


async def test_saldo_efetivo_de_item_bom_nao_aprova_o_pedido_com_outro_item_sem_minima(
    client, db: AsyncSession, make_user, auth_as, categoria_de_venda
):
    """Revisão, achado 1: o Saldo Efetivo olhava só o item editado, mas a decisão vale para o
    pedido inteiro — aprovar pelo item bom liberava junto o item sem conta do mesmo pedido, e o
    robô deixava de segurar. Agora outro item sem mínima também segura, nos dois caminhos."""
    from app.services import margem_auto_hold

    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    sem_conta = await categoria_de_venda(conta=None, minima_pct=None)
    conta10 = await categoria_de_venda(categoria="básico", conta="Shopee 10", minima_pct="10.00")

    async def _pedido(pedido: str, plataforma: str, *, com_item_sem_conta: bool = True) -> str:
        if com_item_sem_conta:
            await _linha(
                db, pedido=pedido, margem=0.44, categoria=sem_conta.categoria_id,
                plataforma=plataforma, item_index=0,
            )
        return await _linha(
            db, pedido=pedido, margem=None, categoria=conta10.categoria_id,
            conta=conta10.conta_id, conta_nome="Shopee 10", plataforma=plataforma,
            custo=100, item_index=1,
        )

    lapis = await _pedido("330101", "amazon")
    manual = await _pedido("330102", "ml")
    sozinho = await _pedido("330103", "amazon", com_item_sem_conta=False)

    # Lápis (grava no Bling): o item editado fica com 100% (mínima 10%), mas o outro está sem conta.
    res = await client.post(
        f"/api/margens/marketplace/{lapis}/sync-saldo-final", json={"valor_base": 200}
    )
    assert res.status_code == 200
    corpo = res.json()
    assert corpo["status"] == "Pendente"
    assert corpo["margem"] == pytest.approx(1.0)
    assert corpo["margem_minima"] == pytest.approx(0.10)
    assert corpo["motivo_sem_minima"] is None
    assert corpo["frases_sem_minima"] == [FRASE_SEM_CONTA]

    # Saldo manual (ML): o mesmo.
    res = await client.put(f"/api/margens/marketplace/{manual}/saldo-manual", json={"valor": 200})
    assert res.status_code == 200
    corpo = res.json()
    assert corpo["status"] == "Pendente"
    assert corpo["frases_sem_minima"] == [FRASE_SEM_CONTA]

    # Sem o item sem conta, o mesmo item aprova (a régua de antes continua).
    res = await client.post(
        f"/api/margens/marketplace/{sozinho}/sync-saldo-final", json={"valor_base": 200}
    )
    assert res.json()["status"] == "Aprovado"
    assert res.json()["frases_sem_minima"] == []

    resp = await client.get("/api/margens/marketplace?situacao=all&limit=500")
    for it in resp.json()["items"]:
        if it["pedido_bling"] in ("330101", "330102"):
            assert it["status"] == "Pendente", (it["pedido_bling"], it["sku"])
    assert await _status_no_bling_orders(db, "330101") == ("Pendente", None)

    fake = _FakeBling()
    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)
    assert res["held"] == 2
    assert sorted(b for b, _ in fake.situacao_calls) == [330101, 330102]


async def test_saldo_efetivo_nao_desfaz_a_decisao_gravada_do_item_sem_minima(
    client, db: AsyncSession, make_user, auth_as, categoria_de_venda
):
    """Revisão, achado 2: com o item sem conta, o Saldo Efetivo sempre caía em Pendente e apagava
    o Aprovado que uma pessoa já tinha dado — e o robô segurava de novo. Decisão gravada não muda
    por falta de mínima (o saldo não mexe nisso); abaixo da mínima em número continua voltando
    para Pendente, como antes."""
    from app.services import margem_auto_hold

    quem_aprovou = await make_user(permissions=_margem_permissions())
    editor = await make_user(permissions=_margem_permissions())
    auth_as(editor)
    sem_conta = await categoria_de_venda(conta=None, minima_pct=None)
    conta10 = await categoria_de_venda(categoria="básico", conta="Shopee 10", minima_pct="10.00")
    leaf = sem_conta.categoria_id

    aprovado = await _linha(
        db, pedido="330201", margem=0.44, categoria=leaf, plataforma="amazon", custo=100,
        status="Aprovado", aprovado_por=quem_aprovou.id,
    )
    aprovado_ml = await _linha(
        db, pedido="330202", margem=0.44, categoria=leaf, plataforma="ml", custo=100,
        status="Aprovado", aprovado_por=quem_aprovou.id,
    )
    reprovado = await _linha(
        db, pedido="330203", margem=0.44, categoria=leaf, plataforma="amazon", custo=100,
        status="Reprovado", aprovado_por=quem_aprovou.id,
    )
    # Pedido aprovado com um item sem conta e o item editado bom.
    await _linha(
        db, pedido="330204", margem=0.44, categoria=leaf, plataforma="amazon",
        status="Aprovado", aprovado_por=quem_aprovou.id, item_index=0,
    )
    bom = await _linha(
        db, pedido="330204", margem=None, categoria=conta10.categoria_id,
        conta=conta10.conta_id, conta_nome="Shopee 10", plataforma="amazon", custo=100,
        status="Aprovado", aprovado_por=quem_aprovou.id, item_index=1,
    )
    # Controle: com mínima, a margem recalculada abaixo dela volta para Pendente (como antes).
    abaixo = await _linha(
        db, pedido="330205", margem=None, categoria=conta10.categoria_id,
        conta=conta10.conta_id, conta_nome="Shopee 10", plataforma="amazon", custo=100,
        status="Aprovado", aprovado_por=quem_aprovou.id,
    )

    for item, esperado in ((aprovado, "Aprovado"), (reprovado, "Reprovado"), (bom, "Aprovado")):
        res = await client.post(
            f"/api/margens/marketplace/{item}/sync-saldo-final", json={"valor_base": 200}
        )
        assert res.status_code == 200
        assert res.json()["status"] == esperado
        assert res.json()["frases_sem_minima"] == [FRASE_SEM_CONTA]
    res = await client.put(
        f"/api/margens/marketplace/{aprovado_ml}/saldo-manual", json={"valor": 200}
    )
    assert res.status_code == 200
    assert res.json()["status"] == "Aprovado"
    res = await client.post(
        f"/api/margens/marketplace/{abaixo}/sync-saldo-final", json={"valor_base": 105}
    )
    assert res.json()["status"] == "Pendente"

    for pedido in ("330201", "330202", "330204"):
        assert await _status_no_bling_orders(db, pedido) == ("Aprovado", quem_aprovou.id), pedido
    assert await _status_no_bling_orders(db, "330203") == ("Reprovado", quem_aprovou.id)
    assert await _status_no_bling_orders(db, "330205") == ("Pendente", None)
    snapshot = dict(
        (
            await db.execute(
                text(
                    "SELECT DISTINCT pedido_bling, bling_status_margem FROM verificar_margem"
                    " WHERE pedido_bling IN ('330201', '330202', '330203', '330204')"
                )
            )
        ).all()
    )
    assert snapshot == {
        "330201": "Aprovado",
        "330202": "Aprovado",
        "330203": "Reprovado",
        "330204": "Aprovado",
    }

    # O robô não segura de novo o que a pessoa decidiu; só o 330205 (abaixo da mínima).
    fake = _FakeBling()
    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)
    assert res["held"] == 1
    assert fake.situacao_calls == [(330205, 83955)]


async def test_vigia_mostra_a_margem_dos_itens_em_margem_baixa(
    db: AsyncSession, robo_margem, categoria_de_venda, monkeypatch
):
    """Revisão, achados 3 e 4: o Vigia mostrava a menor margem do pedido inteiro, então a frase do
    item sem conta saía ao lado do número de um item saudável (ou de um número no lugar de "em
    branco"). Agora é a margem dos itens em margem baixa, a mesma do Threema e do Informar."""
    from app.routers.informar import _pedidos_margem
    from app.services import margem_auto_hold
    from app.services.informar import mensagem_margem_pedido

    await robo_margem(lista="AAAA1111")
    enviados = _threema_fake(monkeypatch)
    sem_conta = await categoria_de_venda(conta=None, minima_pct=None)
    conta10 = await categoria_de_venda(categoria="básico", conta="Shopee 10", minima_pct="10.00")
    conta25 = await categoria_de_venda(categoria="top", conta="Shopee 25", minima_pct="25.00")

    async def _bom(pedido: str, margem: float, plataforma: str = "ml") -> None:
        await _linha(
            db, pedido=pedido, margem=margem, categoria=conta10.categoria_id,
            conta=conta10.conta_id, conta_nome="Shopee 10", plataforma=plataforma, item_index=1,
        )

    # 330001: item sem conta a 44% e um item saudável a 30%.
    await _linha(db, pedido="330001", margem=0.44, categoria=sem_conta.categoria_id, item_index=0)
    await _bom("330001", 0.30)
    # 330002: item sem conta sem margem (Amazon sem custo) e um item saudável a 30%.
    await _linha(
        db, pedido="330002", margem=None, categoria=sem_conta.categoria_id,
        plataforma="amazon", item_index=0,
    )
    await _bom("330002", 0.30, plataforma="amazon")
    # 330003 (sem motivo): item abaixo da mínima (20% < 25%) e um saudável com margem menor (15%).
    await _linha(
        db, pedido="330003", margem=0.20, categoria=conta25.categoria_id,
        conta=conta25.conta_id, conta_nome="Shopee 25", item_index=0,
    )
    await _bom("330003", 0.15)

    informar = {p.pedido: p for p in await _pedidos_margem(db)}
    fake = _FakeBling()
    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)
    assert res["held"] == 3
    threema = _por_pedido(enviados)
    detalhes = await _detalhes_do_vigia(db)

    esperado = {
        "330001": f"44% ({FRASE_SEM_CONTA})",
        "330002": f"em branco ({FRASE_SEM_CONTA})",
        "330003": "20% (mínimo 25%)",
    }
    for pedido, margem in esperado.items():
        assert _linha_margem(mensagem_margem_pedido(informar[pedido], cabecalho="M")) == (
            f"Margem: {margem}"
        ), pedido
        assert _linha_margem(threema[pedido]) == f"Margem: {margem}", pedido
        assert f"margem {margem}" in detalhes[f"segurado:{pedido}"], pedido
    assert "30%" not in detalhes["segurado:330001"]
    assert "30%" not in detalhes["segurado:330002"]
    assert "15%" not in detalhes["segurado:330003"]


async def test_motivo_do_item_sem_minima_nao_diz_abaixo_do_minimo(
    db: AsyncSession, robo_margem, categoria_de_venda, monkeypatch
):
    """Revisão, achado 5: o item segurado só por falta de mínima saía com "Motivo: margem abaixo
    do mínimo" e o rodapé "por margem abaixo da mínima" — mas ele não tem mínima, e a linha
    "Margem: 44% (loja ...)" dizia outra coisa. Agora o motivo é "item sem margem mínima" no
    Threema, no Informar e no Vigia; com item abaixo da mínima também, os dois."""
    from app.routers.informar import _pedidos_margem
    from app.services import margem_auto_hold

    await robo_margem(lista="AAAA1111")
    enviados = _threema_fake(monkeypatch)
    sem_conta = await categoria_de_venda(conta=None, minima_pct=None)
    conta25 = await categoria_de_venda(categoria="top", conta="Shopee 25", minima_pct="25.00")

    async def _abaixo(pedido: str, item_index: int = 0) -> None:
        await _linha(
            db, pedido=pedido, margem=0.20, categoria=conta25.categoria_id,
            conta=conta25.conta_id, conta_nome="Shopee 25", item_index=item_index,
        )

    # 330401: só o item sem conta (44%).
    await _linha(db, pedido="330401", margem=0.44, categoria=sem_conta.categoria_id)
    # 330402: item sem conta e item abaixo da mínima.
    await _linha(
        db, pedido="330402", margem=0.44, categoria=sem_conta.categoria_id, item_index=0
    )
    await _abaixo("330402", item_index=1)
    # 330403: só abaixo da mínima (como antes).
    await _abaixo("330403")

    so = margem_auto_hold.MOTIVO_SEM_MINIMA
    assert so == "item sem margem mínima"
    esperado = {
        "330401": (so, so),
        "330402": (
            f"margem abaixo do mínimo e {so}",
            f"margem abaixo da mínima e {so}",
        ),
        "330403": ("margem abaixo do mínimo", "margem abaixo da mínima"),
    }

    informar = {p.pedido: p for p in await _pedidos_margem(db)}
    fake = _FakeBling()
    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)
    assert res["held"] == 3
    threema = _por_pedido(enviados)
    detalhes = await _detalhes_do_vigia(db)

    for pedido, (motivo, rodape) in esperado.items():
        assert informar[pedido].motivo == motivo, pedido
        linhas = threema[pedido].splitlines()
        assert f"Motivo: {motivo}" in linhas, pedido
        assert any(
            linha.startswith(f"Segurado para análise por {rodape} — ") for linha in linhas
        ), pedido
        assert f"motivo: {motivo} · " in detalhes[f"segurado:{pedido}"], pedido
    # Só o item sem conta: nada de "abaixo" em lugar nenhum da mensagem.
    assert "abaixo" not in threema["330401"]
    assert "abaixo" not in detalhes["segurado:330401"]
    assert _linha_margem(threema["330401"]) == f"Margem: 44% ({FRASE_SEM_CONTA})"
