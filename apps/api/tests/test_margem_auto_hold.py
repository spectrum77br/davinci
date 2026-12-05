"""Auto-hold da Margem (services/margem_auto_hold): pendente "Em aberto" é
segurado no Bling (Aguardando Cancelamento 83955 + recado nas Observações) e
PERMANECE visível na aba Pendentes até o humano decidir.

Cobre: quem é segurado (e quem NÃO é), idempotência entre ticks, falha isolada
por pedido, kill-switch, visibilidade na listagem (o pino
bling_status_margem='Pendente' abre exceção no filtro base), o espelho da
situação no snapshot ao Aprovar um pedido segurado (sem ele a linha aprovada
sumia de todas as abas até o próximo rebuild) e a conferência da situação AO
VIVO antes de segurar (02/10, caso 291997: o robô segurava de novo pedido que
o Bling já tinha em Aguardando Cancelamento).

02/12/2026 (dono: "precisamos remover essas regra de reprovar
automaticamente"): margem abaixo da mínima também só SEGURA — pino 'Pendente',
a linha fica na aba Pendentes, o recado diz "segurado para análise (margem X%
abaixo da mínima Y%)" e o Threema pergunta "aprovar?" com o link de
aprovar (o de reprovar saiu em 04/12/2026). Os testes que antes esperavam 'Reprovado' foram trocados para o hold.

M-506 (05/12/2026): item sem categoria de venda/conta/Margem mínima na conta
não é liberado (o porquê tem teste próprio em
test_margem_motivo_sem_minima_m506). Aqui o item semeado tem categoria
marcada + conta com a mínima de sempre (fixture _categoria_de_venda_no_seed).
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, ProdutoCondicaoEspecial, SituacaoBling
from app.routers import margens as margens_router
from app.services import margem_auto_hold
from app.services.margem_audit import record_margem_audit
from tests.conftest import CategoriaDeVenda

pytestmark = pytest.mark.asyncio

HOJE = date(2026, 8, 21)

# M-506 (05/12/2026): onde o _seed_pedido acha o ajudante `categoria_de_venda` do conftest (na
# sessão do teste, db.info) e as categorias que já criou no teste, por mínima.
_FABRICA_CATEGORIA = "seed_pedido_categoria_de_venda"
_CATEGORIAS_CRIADAS = "seed_pedido_categorias_criadas"


@pytest.fixture(autouse=True)
def _categoria_de_venda_no_seed(db: AsyncSession, categoria_de_venda) -> None:
    """M-506 (05/12/2026): item sem categoria de venda (ou sem conta, ou com a Margem mínima da
    conta vazia) não tem mínima e fica preso com o porquê (routers/margens.
    _MOTIVO_SEM_MINIMA_SQL) — a mínima antiga (v.margem_minima) deixou de ser reserva. Estes
    testes são de outra coisa (hold, recado, Threema, saldo, aprovação) e contam com o item com
    mínima: o _seed_pedido grava a categoria marcada + a conta com Margem mínima = `minima` × 100
    (10% → 10,00), pelo ajudante do conftest, e a mínima e o resultado seguem os de antes.
    Quem importa o _seed_pedido pode importar esta fixture junto para ter o mesmo; sem ela, o
    item fica sem categoria (motivo sem_categoria)."""
    db.info[_FABRICA_CATEGORIA] = categoria_de_venda


async def _categoria_do_seed(db: AsyncSession, minima: float) -> CategoriaDeVenda | None:
    """A categoria marcada + conta com Margem mínima `minima` (fração: 0.10 → 10,00) — uma por
    mínima em cada teste. None quando a fixture acima não está ligada (o item fica sem
    categoria, como o módulo que importa o _seed_pedido sem ela gravava)."""
    fabrica = db.info.get(_FABRICA_CATEGORIA)
    if fabrica is None:
        return None
    criadas: dict[float, CategoriaDeVenda] = db.info.setdefault(_CATEGORIAS_CRIADAS, {})
    if minima not in criadas:
        criadas[minima] = await fabrica(minima_pct=Decimal(str(minima)) * 100)
    return criadas[minima]


def _http_error(status: int, body: str) -> httpx.HTTPStatusError:
    req = httpx.Request("PUT", "https://api.bling.com.br/Api/v3/pedidos/vendas/1")
    resp = httpx.Response(status, request=req, text=body)
    return httpx.HTTPStatusError(f"{status}", request=req, response=resp)


class FakeBling:
    """Grava as chamadas que o hold faz no Bling (get/PUT observações/situação).

    `situacao` = a situação do pedido no GET ao vivo (6 = Em aberto, a única
    que o robô segura; None = GET sem o campo); `situacoes` troca por pedido.
    `ja_estava_for` = pedidos cujo PATCH responde "a venda possui a mesma
    situação" (False, como o BlingClient); nos demais o fake devolve None —
    o robô só trata `is False` como "já estava"."""

    def __init__(
        self,
        observacoes: str | None = None,
        *,
        situacao: int | None = 6,
        situacoes: dict[int, int | None] | None = None,
        fail_situacao_for: set[int] | None = None,
        fail_obs_for: dict[int, int] | None = None,
        ja_estava_for: set[int] | None = None,
    ) -> None:
        self._observacoes = observacoes
        self.situacao = situacao
        self.situacoes = situacoes or {}
        self.fail_situacao_for = fail_situacao_for or set()
        self.fail_obs_for = fail_obs_for or {}
        self.ja_estava_for = ja_estava_for or set()
        self.get_calls: list[int] = []
        self.put_bodies: list[tuple[int, dict]] = []
        self.situacao_calls: list[tuple[int, int]] = []

    async def get_order(self, bling_id: int) -> dict:
        self.get_calls.append(bling_id)
        order: dict = {
            "id": bling_id,
            "numero": "291670",
            "observacoes": self._observacoes,
            "contato": {"id": 1, "nome": "Cliente"},
            "itens": [{"id": 10, "codigo": "sku-1"}],
        }
        situacao = self.situacoes.get(bling_id, self.situacao)
        if situacao is not None:
            order["situacao"] = {"id": situacao, "valor": 0}
        return order

    async def update_order(self, bling_id: int, body: dict) -> None:
        if bling_id in self.fail_obs_for:
            raise _http_error(
                self.fail_obs_for[bling_id],
                '{"error":{"fields":[{"code":67,"msg":"saldo insuficiente"}]}}',
            )
        self.put_bodies.append((bling_id, body))

    async def update_order_situacao(self, bling_id: int, situacao_id: int) -> bool | None:
        if bling_id in self.fail_situacao_for:
            raise RuntimeError("bling fora do ar")
        self.situacao_calls.append((bling_id, situacao_id))
        if bling_id in self.ja_estava_for:
            return False
        return None


async def _seed_pedido(
    db: AsyncSession,
    *,
    pedido: str,
    bling_id: int,
    situacao: str = "6",
    status: str | None = None,
    margem_baixa: bool = True,
    margem: float | None = None,
    minima: float = 0.10,
    saldo_gap: bool = False,
    saldo_aguardando: bool = False,
    frete_estourado: bool = False,
    plataforma: str = "amazon",
    loja: str | None = None,
    lucro: float | None = None,
    data: datetime | None = None,
    leaf_segment_id: object = None,
    categoria: CategoriaDeVenda | None = None,
    custo: float | None = None,
    margem_null: bool = False,
) -> None:
    """Uma linha em bling_orders + uma linha-item no snapshot verificar_margem.

    margem_baixa → marketplace_margem 0.05 (5%) < mínima 0.10 (10%)
    — o snapshot guarda FRAÇÃO, como em produção. `margem`/`minima` mudam os
    valores (ex.: margem=-0.05 pro auto-reprovo; margem=0.75 pro alerta de
    margem fora do normal).
    minima → M-506 (05/12/2026): a mínima do item vem da conta da categoria
    de venda (M-497), não mais de v.margem_minima. Com a fixture
    _categoria_de_venda_no_seed ligada, o item ganha a categoria marcada + a
    conta com Margem mínima `minima` × 100 (só de 0 a 1: a conta aceita de 0
    a 100%). `minima` continua gravada em v.margem_minima, que não decide.
    saldo_gap → valorbase 100 vs líquido 80 (divergência real > R$0,01).
    saldo_aguardando → valorbase presente e líquido NULL (não reconciliado).
    frete_estourado → frete plataforma 30 > frete anúncio 10.
    plataforma → 'amazon' por padrão (sujeita à triagem de saldo); use
    'ml'/'shopee' para exercitar a isenção do motivo saldo.
    data → data do pedido.
    categoria → a categoria de venda e a conta do item (ajudante
    `categoria_de_venda` do conftest), no lugar da de `minima`.
    leaf_segment_id → só a categoria de venda, sem conta (sem `categoria`).
    custo → bling_custo_produtos (âncora Bling da margem — Amazon sem repasse).
    margem_null → marketplace_margem NULL (sem repasse real, como em produção).
    """
    if categoria is None and leaf_segment_id is None:
        categoria = await _categoria_do_seed(db, minima)
    conta_id = conta_nome = None
    if categoria is not None:
        leaf_segment_id = categoria.categoria_id
        conta_id, conta_nome = categoria.conta_id, categoria.conta
    # Catálogo id→nome (merge = idempotente entre seeds do mesmo teste): os
    # espelhos de situação também gravam situacao_nome via subselect daqui.
    await db.merge(SituacaoBling(id=6, nome="Em aberto"))
    await db.merge(SituacaoBling(id=12, nome="Cancelado"))
    await db.merge(SituacaoBling(id=83955, nome="Aguardando Cancelamento"))
    db.add(
        BlingOrder(
            bling_id=bling_id,
            numero=pedido,
            item_codigo=f"sku-{pedido}",
            item_index=0,
            situacao=situacao,
            status=status,
        )
    )
    await db.commit()
    await db.execute(
        text(
            """
            INSERT INTO verificar_margem (
                bling_order_item_id, pedido_bling, bling_id, sku,
                situacao, situacao_nome, plataforma_bling, loja_nome,
                item_proportion, bling_status_margem,
                marketplace_margem, margem_minima, marketplace_lucro,
                bling_valorbase_item,
                marketplace_liquido_base_margem_item,
                evento_frete_anuncio, marketplace_frete_real_cobrado_item,
                data, pricing_leaf_segment_id,
                pricing_account_id, pricing_account_name,
                bling_custo_produtos
            )
            VALUES (
                :id, :pedido, :bling_id, :sku,
                :situacao, :situacao_nome, :plataforma, :loja,
                1, :status,
                :margem, :minima, :lucro,
                :valorbase,
                :liquido,
                :frete_anuncio, :frete_pago,
                :data, :leaf_segment_id,
                :conta_id, :conta_nome,
                :custo
            )
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "pedido": pedido,
            "bling_id": bling_id,
            "sku": f"sku-{pedido}",
            "situacao": situacao,
            "situacao_nome": {
                "83955": "Aguardando Cancelamento",
                "12": "Cancelado",
            }.get(situacao, "Em aberto"),
            "status": status,
            "margem": (
                None
                if margem_null
                else margem if margem is not None else (0.05 if margem_baixa else 0.5)
            ),
            "custo": custo,
            "minima": minima,
            "lucro": lucro,
            "valorbase": 100 if (saldo_gap or saldo_aguardando) else None,
            "liquido": 80 if saldo_gap else None,
            "frete_anuncio": 10 if frete_estourado else None,
            "frete_pago": 30 if frete_estourado else None,
            "plataforma": plataforma,
            "loja": loja,
            "data": data,
            "leaf_segment_id": (
                None if leaf_segment_id is None else str(leaf_segment_id)
            ),
            "conta_id": None if conta_id is None else str(conta_id),
            "conta_nome": conta_nome,
        },
    )
    await db.commit()


async def _snapshot(db: AsyncSession, pedido: str) -> dict:
    return (
        (
            await db.execute(
                text(
                    "SELECT situacao, situacao_nome, bling_status_margem "
                    "FROM verificar_margem WHERE pedido_bling = :p"
                ),
                {"p": pedido},
            )
        )
        .mappings()
        .one()
    )


async def _audits(db: AsyncSession, pedido: str) -> list[dict]:
    return [
        dict(r)
        for r in (
            await db.execute(
                text(
                    "SELECT acao, valor_antigo, valor_novo, origem, mudado_por "
                    "FROM margem_audit WHERE pedido_bling = :p ORDER BY created_at"
                ),
                {"p": pedido},
            )
        ).mappings()
    ]


async def test_segura_pendente_em_aberto_por_margem_baixa(db: AsyncSession):
    """Margem baixa POSITIVA (5% < 10%) SEGURA para análise (02/12/2026; de
    11/09 a 02/12 reprovava direto): recado no Bling com os números, 83955 e
    pino 'Pendente' — a linha fica na aba Pendentes pra alguém decidir. Nada
    de "reprovado automaticamente"."""
    await _seed_pedido(db, pedido="291670", bling_id=111)
    fake = FakeBling(observacoes="obs antiga do pedido")

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    # Bling: recado datado NO TOPO preservando o texto antigo, depois situação.
    assert fake.get_calls == [111]
    assert len(fake.put_bodies) == 1
    obs = fake.put_bodies[0][1]["observacoes"]
    assert obs.startswith(
        "21/08 - Margem DaVinci: pedido segurado para análise "
        "(margem 5% abaixo da mínima 10%) — situação movida para Aguardando Cancelamento."
    )
    assert "reprovado" not in obs
    assert obs.endswith("\nobs antiga do pedido")
    assert fake.situacao_calls == [(111, 83955)]
    # Espelhos locais: bling_orders + snapshot com o pino 'Pendente'.
    order = (
        await db.execute(
            text("SELECT situacao, status FROM bling_orders WHERE bling_id = 111")
        )
    ).one()
    assert tuple(order) == ("83955", "Pendente")
    snap = await _snapshot(db, "291670")
    assert snap["situacao"] == "83955"
    assert snap["situacao_nome"] == "Aguardando Cancelamento"
    assert snap["bling_status_margem"] == "Pendente"
    # Auditoria: situação E a marca de "segurado por margem" (status →
    # 'Pendente') como ação do robô (mudado_por NULL).
    audits = sorted(await _audits(db, "291670"), key=lambda a: a["acao"])
    assert audits == [
        {
            "acao": "situacao",
            "valor_antigo": "6",
            "valor_novo": "83955",
            "origem": "margens_auto",
            "mudado_por": None,
        },
        {
            "acao": "status",
            "valor_antigo": None,
            "valor_novo": "Pendente",
            "origem": "margens_auto",
            "mudado_por": None,
        },
    ]


async def test_segundo_tick_nao_repete(db: AsyncSession):
    await _seed_pedido(db, pedido="291670", bling_id=111)
    await margem_auto_hold.run(db, client=FakeBling(), hoje=HOJE)

    fake2 = FakeBling()
    res = await margem_auto_hold.run(db, client=fake2, hoje=HOJE)

    # Situação espelhada '83955' já não é '6' → não é mais candidato.
    assert res == {"held": 0, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert fake2.get_calls == []
    assert fake2.situacao_calls == []


async def test_observacao_ja_escrita_hoje_nao_duplica(db: AsyncSession):
    """PUT de ontem OK mas situação falhou → retry do dia só refaz a situação."""
    await _seed_pedido(db, pedido="291670", bling_id=111)
    linha = f"{HOJE:%d/%m} - " + margem_auto_hold._mensagem("margem 5% abaixo da mínima 10%")
    fake = FakeBling(observacoes=linha)

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert fake.put_bodies == []  # compose idempotente: nada a reescrever
    assert fake.situacao_calls == [(111, 83955)]


async def test_nao_segura_pedido_que_ja_andou(db: AsyncSession):
    await _seed_pedido(db, pedido="291670", bling_id=111, situacao="15")
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 0, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert fake.situacao_calls == []


async def test_nao_segura_status_aprovado(db: AsyncSession):
    """Aprovado gravado (pós-clique) não volta a ser segurado, mesmo com
    margem baixa e situação de volta a Em aberto."""
    await _seed_pedido(db, pedido="291670", bling_id=111, status="Aprovado")
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 0, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert fake.situacao_calls == []


async def test_nao_segura_gatilho_frete(db: AsyncSession):
    """Frete estourado fica fora (a própria aba Pendentes o exclui)."""
    await _seed_pedido(
        db,
        pedido="291670",
        bling_id=111,
        margem_baixa=True,
        frete_estourado=True,
    )
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 0, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert fake.situacao_calls == []


async def test_segura_pendente_gravado_sem_gatilho(db: AsyncSession):
    """'Pendente' GRAVADO (hold manual da edição de saldo) é segurado com o
    motivo genérico."""
    await _seed_pedido(
        db, pedido="291670", bling_id=111, status="Pendente", margem_baixa=False
    )
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert "pendente de análise" in fake.put_bodies[0][1]["observacoes"]


async def test_motivo_distingue_ramos_do_saldo(db: AsyncSession):
    """Gap real → "saldo divergente"; líquido ainda NULL → "aguardando saldo
    da plataforma" (não acusa divergência que não existe). O 402 é AliExpress:
    Amazon deixou de esperar o repasse em 15/09 e Magalu em 30/09 (testes
    test_amazon_sem_repasse_decide_pela_margem_do_bling e
    test_magalu_sem_adaptador_decide_pela_margem_do_bling)."""
    await _seed_pedido(
        db, pedido="401", bling_id=401, margem_baixa=False, saldo_gap=True
    )
    await _seed_pedido(
        db, pedido="402", bling_id=402, margem_baixa=False, saldo_aguardando=True,
        plataforma="aliexpress",
    )
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 2, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    obs = {bid: body["observacoes"] for bid, body in fake.put_bodies}
    assert "saldo divergente" in obs[401]
    assert "aguardando" not in obs[401]
    assert "aguardando saldo da plataforma" in obs[402]
    assert "divergente" not in obs[402]


async def test_nao_segura_ml_shopee_tiktok_por_saldo(db: AsyncSession):
    """ML/Shopee/TikTok nunca são seguradas por saldo (o saldo da plataforma é
    a fonte da verdade — 01/09): gap real não é divergência
    (_ATTENTION_SALDO_SQL as exclui) e líquido NULL vira "aguardando saldo da
    plataforma" SÓ na aba (_ATTENTION_SALDO_AGUARDANDO_SQL, excluído no WHERE
    de _candidatos_sql — versão da noite: pendente sem hold, para não repetir
    os 13 holds à toa). Margem baixa continua entrando (e só segura, 02/12/2026)."""
    await _seed_pedido(
        db, pedido="501", bling_id=501, margem_baixa=False, saldo_gap=True,
        plataforma="ml",
    )
    await _seed_pedido(
        db, pedido="502", bling_id=502, margem_baixa=False, saldo_aguardando=True,
        plataforma="shopee",
    )
    await _seed_pedido(
        db, pedido="504", bling_id=504, margem_baixa=False, saldo_gap=True,
        plataforma="tiktok",
    )
    await _seed_pedido(
        db, pedido="505", bling_id=505, margem_baixa=False, saldo_aguardando=True,
        plataforma="tiktok",
    )
    await _seed_pedido(
        db, pedido="503", bling_id=503, margem_baixa=True, plataforma="shopee",
    )
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert fake.situacao_calls == [(503, 83955)]
    assert "margem 5% abaixo da mínima 10%" in fake.put_bodies[0][1]["observacoes"]


async def test_amazon_sem_repasse_decide_pela_margem_do_bling(db: AsyncSession):
    """Amazon só publica o repasse DEPOIS do envio (marketplace_financials:
    3-4 dias), então em triagem o líquido real nunca existe — antes, todo
    pedido Amazon era segurado por "aguardando saldo da plataforma" e
    liberado na mão (caso 297371, 15/09). Agora líquido NULL não é pendência
    na Amazon: a margem decide pela âncora Bling (valor_base − frete − taxa
    + reembolso vs custo) — saudável passa sem hold, abaixo da mínima segura
    (02/12/2026; de 11/09 a 02/12 reprovava). Divergência com repasse REAL
    presente continua segurando (ramo b)."""
    # 601: saldo Bling 100, custo 80 → 25% ≥ 10%: passa, sem hold.
    await _seed_pedido(
        db, pedido="601", bling_id=601, margem_null=True, saldo_aguardando=True,
        custo=80,
    )
    # 602: saldo Bling 100, custo 95 → 5,3% < 10%: segura pela margem do Bling.
    await _seed_pedido(
        db, pedido="602", bling_id=602, margem_null=True, saldo_aguardando=True,
        custo=95,
    )
    # 603: repasse real presente e divergente (100 vs 80) → segura (b).
    await _seed_pedido(
        db, pedido="603", bling_id=603, margem_baixa=False, saldo_gap=True, custo=50
    )
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 2, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert sorted(fake.situacao_calls) == [(602, 83955), (603, 83955)]
    obs = {bid: body["observacoes"] for bid, body in fake.put_bodies}
    assert "margem 5,3% abaixo da mínima 10%" in obs[602]
    assert "aguardando" not in obs[602]
    assert "saldo divergente" in obs[603]
    # Só o 602 e o 603 (os dois segurados) mudam de situação no espelho.
    situacoes = {
        r.numero: r.situacao
        for r in (await db.execute(text("SELECT numero, situacao FROM bling_orders"))).all()
    }
    assert situacoes["601"] == "6"
    assert situacoes["602"] == "83955"
    assert situacoes["603"] == "83955"


async def test_magalu_sem_adaptador_decide_pela_margem_do_bling(db: AsyncSession):
    """Magalu não tem adaptador financeiro (marketplace_financials só cobre
    Shopee/ML/Amazon/TikTok): o líquido real NUNCA chega, e todo pedido Magalu
    era segurado por "aguardando saldo da plataforma" (caso 299836, 30/09,
    margem Bling de 193%). Agora segue a regra da Amazon: saudável pela âncora
    Bling passa sem hold, abaixo da mínima segura (02/12/2026)."""
    # 701: saldo Bling 100, custo 80 → 25% ≥ 10%: passa, sem hold.
    await _seed_pedido(
        db, pedido="701", bling_id=701, margem_null=True, saldo_aguardando=True,
        custo=80, plataforma="magalu",
    )
    # 702: saldo Bling 100, custo 95 → 5,3% < 10%: segura pela margem do Bling.
    await _seed_pedido(
        db, pedido="702", bling_id=702, margem_null=True, saldo_aguardando=True,
        custo=95, plataforma="magalu",
    )
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert fake.situacao_calls == [(702, 83955)]
    obs = {bid: body["observacoes"] for bid, body in fake.put_bodies}
    assert 701 not in obs
    assert "margem 5,3% abaixo da mínima 10%" in obs[702]
    assert "aguardando" not in obs[702]


async def test_temu_sem_adaptador_decide_pela_margem_do_bling(db: AsyncSession):
    """Temu também não tem adaptador financeiro: o saldo nunca chega e o pedido
    ficava segurado por "aguardando saldo da plataforma" até alguém aprovar na
    mão (305821, 305980). Segue a regra da Magalu: saudável pela âncora Bling
    passa sem hold, abaixo da mínima segura (02/12/2026)."""
    # 703: saldo Bling 100, custo 80 → 25% ≥ 10%: passa, sem hold.
    await _seed_pedido(
        db, pedido="703", bling_id=703, margem_null=True, saldo_aguardando=True,
        custo=80, plataforma="temu",
    )
    # 704: saldo Bling 100, custo 95 → 5,3% < 10%: segura pela margem do Bling.
    await _seed_pedido(
        db, pedido="704", bling_id=704, margem_null=True, saldo_aguardando=True,
        custo=95, plataforma="temu",
    )
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert fake.situacao_calls == [(704, 83955)]
    obs = {bid: body["observacoes"] for bid, body in fake.put_bodies}
    assert 703 not in obs
    assert "margem 5,3% abaixo da mínima 10%" in obs[704]
    assert "aguardando" not in obs[704]


async def test_obs_rejeitada_pelo_bling_ainda_segura_o_pedido(db: AsyncSession):
    """Bling recusa o PUT da venda com 400 (ex.: erro 67, estoque insuficiente
    — caso real do 291676): determinístico, retry nunca resolveria. O recado
    fica de fora, mas o pedido É segurado (o PATCH de situação usa endpoint
    dedicado e não revalida a venda)."""
    await _seed_pedido(db, pedido="291676", bling_id=444)
    fake = FakeBling(fail_obs_for={444: 400})

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert fake.put_bodies == []  # recado rejeitado
    assert fake.situacao_calls == [(444, 83955)]
    snap = await _snapshot(db, "291676")
    assert snap["situacao"] == "83955"
    assert snap["bling_status_margem"] == "Pendente"
    assert len(await _audits(db, "291676")) == 2  # situação + status (marca da margem)


async def test_obs_erro_transiente_nao_segura_e_deixa_pro_retry(db: AsyncSession):
    """503 no PUT das Observações = transiente: NÃO segue pra situação — o
    pedido fica como está e o próximo tick refaz os dois passos."""
    await _seed_pedido(db, pedido="291677", bling_id=555)
    fake = FakeBling(fail_obs_for={555: 503})

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 0, "reprovados": 0, "pulados": 0, "failed": 1, "alertas": 0}
    assert fake.situacao_calls == []
    snap = await _snapshot(db, "291677")
    assert snap["situacao"] == "6"
    assert snap["bling_status_margem"] is None
    assert await _audits(db, "291677") == []


async def test_robo_desligado_no_painel_nao_mexe_em_nada(db: AsyncSession, robo_margem):
    """Um botão só (25/09): Robô da Margem `desligado` na Ouvidoria → o hold
    não roda — nem Bling, nem espelho, nem auditoria. Antes o botão do painel
    desligava só o fiscal e a Margem seguia segurando (teste do Cairo)."""
    await _seed_pedido(db, pedido="291670", bling_id=111)
    await robo_margem(lista="AAAA1111", modo="desligado")
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {
        "held": 0,
        "reprovados": 0,
        "pulados": 0,
        "failed": 0,
        "alertas": 0,
        "skipped": "desligado",
    }
    assert fake.get_calls == [] and fake.situacao_calls == []
    assert (await _snapshot(db, "291670"))["situacao"] == "6"
    assert await _audits(db, "291670") == []


async def test_robo_silencioso_segura_mas_nao_manda_threema(
    db: AsyncSession, monkeypatch, robo_margem
):
    """`silencioso`: o robô age igual (segura no Bling), mas NENHUM Threema
    sai — nem a pergunta com os links de aprovar e reprovar pelo celular,
    mesmo com a lista cheia."""
    from app.services import threema

    await _seed_pedido(db, pedido="291670", bling_id=111)
    await robo_margem(lista="AAAA1111", modo="silencioso")
    enviados: list[str] = []

    class _FakeThreema:
        def __init__(self, *a: object, **k: object) -> None: ...

        async def send_to_all(self, msg: str, recipients: list[str]) -> dict:
            enviados.append(msg)
            return {"sent": list(recipients), "failed": []}

    monkeypatch.setattr(threema, "ThreemaClient", _FakeThreema)
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert fake.situacao_calls == [(111, 83955)]
    assert enviados == []
    assert (await _snapshot(db, "291670"))["bling_status_margem"] == "Pendente"


async def test_falha_num_pedido_nao_derruba_os_demais(db: AsyncSession):
    await _seed_pedido(db, pedido="100", bling_id=111)
    await _seed_pedido(db, pedido="200", bling_id=222)
    fake = FakeBling(fail_situacao_for={111})

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 1, "alertas": 0}
    assert fake.situacao_calls == [(222, 83955)]
    # O que falhou ficou como estava (rollback) e continua candidato.
    snap_fail = await _snapshot(db, "100")
    assert snap_fail["situacao"] == "6"
    assert snap_fail["bling_status_margem"] is None
    assert await _audits(db, "100") == []
    # O que deu certo foi espelhado + auditado.
    snap_ok = await _snapshot(db, "200")
    assert snap_ok["situacao"] == "83955"
    assert len(await _audits(db, "200")) == 2  # situação + status (marca da margem)


def _margem_permissions() -> dict:
    return {"margem": {"view": True, "edit": True, "delete": False}}


async def test_listagem_mostra_segurado_e_esconde_os_outros_83955(
    client, db: AsyncSession, make_user, auth_as
):
    """Exceção de visibilidade: 83955 + pino 'Pendente' (auto-hold) aparece;
    83955 + NULL (controle de estoque) e 83955 + 'Reprovado' (clique) seguem
    ocultos como sempre."""
    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    await _seed_pedido(db, pedido="301", bling_id=301, situacao="83955", status="Pendente")
    await _seed_pedido(db, pedido="302", bling_id=302, situacao="83955", status=None)
    await _seed_pedido(
        db, pedido="303", bling_id=303, situacao="83955", status="Reprovado"
    )

    response = await client.get("/api/margens/marketplace")

    assert response.status_code == 200
    pedidos = {item["pedido_bling"] for item in response.json()["items"]}
    assert "301" in pedidos
    assert "302" not in pedidos
    assert "303" not in pedidos

    # E o segurado aparece na aba Pendentes (filtro status=Pendente).
    response = await client.get("/api/margens/marketplace?status=Pendente")
    assert response.status_code == 200
    pedidos = {item["pedido_bling"] for item in response.json()["items"]}
    assert "301" in pedidos


async def test_aprovar_pedido_segurado_espelha_situacao_no_snapshot(
    client, db: AsyncSession, make_user, auth_as, monkeypatch
):
    """Aprovar um auto-segurado devolve o pedido ao fluxo (direto para 6 no Bling, M-174) e o
    snapshot ganha a situação nova NA HORA — sem o espelho, a linha ficava com
    83955 + 'Aprovado' e o filtro base a escondia de todas as abas até o
    próximo rebuild."""
    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    await _seed_pedido(
        db, pedido="291670", bling_id=111, situacao="83955", status="Pendente"
    )

    class FakeDecisionClient:
        def __init__(self) -> None:
            self.calls: list[tuple[int, int]] = []

        async def update_order_situacao(self, bling_id: int, situacao_id: int) -> None:
            self.calls.append((bling_id, situacao_id))

    fake = FakeDecisionClient()

    async def fake_global_bling_client(session):
        return fake

    monkeypatch.setattr(margens_router, "_global_bling_client", fake_global_bling_client)

    response = await client.patch(
        "/api/margens/marketplace/status/291670",
        json={"status": "Aprovado", "sku": "sku-291670"},
    )

    assert response.status_code == 200
    assert fake.calls == [(111, margens_router.SITUACAO_APROVADO)]
    snap = await _snapshot(db, "291670")
    assert snap["situacao"] == "6"
    assert snap["situacao_nome"] == "Em aberto"
    assert snap["bling_status_margem"] == "Aprovado"


async def test_aprovar_local_only_num_segurado_ainda_solta_no_bling(
    client, db: AsyncSession, make_user, auth_as, monkeypatch
):
    """A UI manda local_only=true quando a pendência é de saldo/frete — mas num
    pedido AUTO-SEGURADO o Aprovar tem de soltar no Bling mesmo assim, senão a
    venda fica presa em Aguardando Cancelamento com status Aprovado (invisível
    em todas as abas)."""
    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    await _seed_pedido(
        db, pedido="291670", bling_id=111, situacao="83955", status="Pendente"
    )

    class FakeDecisionClient:
        def __init__(self) -> None:
            self.calls: list[tuple[int, int]] = []

        async def update_order_situacao(self, bling_id: int, situacao_id: int) -> None:
            self.calls.append((bling_id, situacao_id))

    fake = FakeDecisionClient()

    async def fake_global_bling_client(session):
        return fake

    monkeypatch.setattr(margens_router, "_global_bling_client", fake_global_bling_client)

    response = await client.patch(
        "/api/margens/marketplace/status/291670",
        json={"status": "Aprovado", "sku": "sku-291670", "local_only": True},
    )

    assert response.status_code == 200
    assert fake.calls == [(111, margens_router.SITUACAO_APROVADO)]
    order = (
        await db.execute(
            text("SELECT situacao, status FROM bling_orders WHERE bling_id = 111")
        )
    ).one()
    assert tuple(order) == ("6", "Aprovado")
    snap = await _snapshot(db, "291670")
    assert snap["situacao"] == "6"
    assert snap["bling_status_margem"] == "Aprovado"


class FakeDegrau:
    """Bling da volta do segurado: `situacao`/`nf_id` é o que a leitura devolve,
    `falha_em` é o passo que o Bling recusa, `leitura_falha` derruba o GET."""

    def __init__(
        self,
        *,
        situacao: int = 9,
        nf_id: int = 0,
        falha_em: int | None = None,
        leitura_falha: bool = False,
    ) -> None:
        self.situacao = situacao
        self.nf_id = nf_id
        self.falha_em = falha_em
        self.leitura_falha = leitura_falha
        self.calls: list[tuple[int, int]] = []
        self.get_calls: list[int] = []

    async def get_order(self, bling_id: int) -> dict:
        self.get_calls.append(bling_id)
        if self.leitura_falha:
            raise httpx.ConnectError("bling fora")
        return {"situacao": {"id": self.situacao}, "notaFiscal": {"id": self.nf_id}}

    async def update_order_situacao(self, bling_id: int, situacao_id: int) -> None:
        self.calls.append((bling_id, situacao_id))
        if situacao_id == self.falha_em:
            request = httpx.Request("PATCH", "https://bling.test")
            response = httpx.Response(
                400, json={"error": {"message": "recusado"}}, request=request
            )
            raise httpx.HTTPStatusError("400", request=request, response=response)


async def _seed_degrau(
    db: AsyncSession, monkeypatch, fake: FakeDegrau, *, situacao: str = "9", com_trilha: bool = True
) -> None:
    await _seed_pedido(
        db, pedido="291670", bling_id=111, situacao=situacao, status="Pendente",
        margem_baixa=False,
    )
    if com_trilha:
        await record_margem_audit(
            db,
            acao="situacao",
            pedido_bling="291670",
            bling_id=111,
            sku=None,
            valor_antigo="6",
            valor_novo="83955",
            origem="margens_auto",
            mudado_por=None,
        )
    await db.commit()

    async def fake_global_bling_client(session):
        return fake

    monkeypatch.setattr(margens_router, "_global_bling_client", fake_global_bling_client)


async def _aprovar(client, *, local_only: bool = True):
    return await client.patch(
        "/api/margens/marketplace/status/291670",
        json={"status": "Aprovado", "sku": "sku-291670", "local_only": local_only},
    )


async def _pedido(db: AsyncSession) -> tuple:
    row = (
        await db.execute(text("SELECT situacao, status FROM bling_orders WHERE bling_id = 111"))
    ).one()
    return tuple(row)


async def test_aprovar_parado_no_degrau_termina_em_aberto(
    client, db: AsyncSession, make_user, auth_as, monkeypatch
):
    """O Atendido passou e o Em aberto não: o Aprovar manda só o passo que falta,
    mesmo com local_only. Antes o espelho em 9 caía no local-only, e o pedido
    ficava Aprovado na Margem e parado no Bling (306636, 305980, 305821)."""
    auth_as(await make_user(permissions=_margem_permissions()))
    fake = FakeDegrau()
    await _seed_degrau(db, monkeypatch, fake)

    response = await _aprovar(client)

    assert response.status_code == 200
    assert fake.get_calls == [111]
    assert fake.calls == [(111, margens_router.SITUACAO_APROVADO)]
    assert await _pedido(db) == ("6", "Aprovado")
    snap = await _snapshot(db, "291670")
    assert snap["situacao"] == "6"


async def test_segundo_passo_recusado_avisa_e_aprovar_de_novo_termina(
    client, db: AsyncSession, make_user, auth_as, monkeypatch
):
    """O caminho inteiro do defeito: a direta (M-174) e o 6 da volta recusados, o 9
    passa, a tela avisa e nada fica aprovado. O webhook põe o espelho em 9 e o novo
    Aprovar termina."""
    auth_as(await make_user(permissions=_margem_permissions()))
    fake = FakeDegrau(situacao=83955, falha_em=margens_router.SITUACAO_APROVADO)
    await _seed_degrau(db, monkeypatch, fake, situacao="83955")

    response = await _aprovar(client)

    assert response.status_code == 502
    assert fake.calls == [
        (111, margens_router.SITUACAO_APROVADO),
        (111, margens_router.SITUACAO_ATENDIDO),
        (111, margens_router.SITUACAO_APROVADO),
    ]
    assert "ficou em Atendido" in response.json()["detail"]["message"]
    assert "recusado" in response.json()["detail"]["message"]
    assert await _pedido(db) == ("83955", "Pendente")

    await db.execute(text("UPDATE bling_orders SET situacao = '9' WHERE bling_id = 111"))
    await db.commit()
    fake.situacao = 9
    fake.falha_em = None
    fake.calls.clear()

    response = await _aprovar(client)

    assert response.status_code == 200
    assert fake.calls == [(111, margens_router.SITUACAO_APROVADO)]
    assert await _pedido(db) == ("6", "Aprovado")


async def test_atendido_sem_trilha_do_hold_nao_volta_para_em_aberto(
    client, db: AsyncSession, make_user, auth_as, monkeypatch
):
    """Atendido também é pedido que já saiu: sem a trilha do hold, o Aprovar
    continua só no DaVinci. Devolver a Em aberto refaria nota e etiqueta."""
    auth_as(await make_user(permissions=_margem_permissions()))
    fake = FakeDegrau()
    await _seed_degrau(db, monkeypatch, fake, com_trilha=False)

    response = await _aprovar(client)

    assert response.status_code == 200
    assert fake.calls == [] and fake.get_calls == []
    assert await _pedido(db) == ("9", "Aprovado")


async def test_atendido_com_etiqueta_nao_volta_para_em_aberto(
    client, db: AsyncSession, make_user, auth_as, monkeypatch
):
    """A trilha diz hold, mas a etiqueta saiu depois: o pedido andou por fora."""
    auth_as(await make_user(permissions=_margem_permissions()))
    fake = FakeDegrau()
    await _seed_degrau(db, monkeypatch, fake)
    await db.execute(
        text("UPDATE bling_orders SET em_andamento_data = now() WHERE bling_id = 111")
    )
    await db.commit()

    response = await _aprovar(client)

    assert response.status_code == 200
    assert fake.calls == [] and fake.get_calls == []
    assert await _pedido(db) == ("9", "Aprovado")


async def test_degrau_que_ja_mudou_no_bling_nao_recebe_patch(
    client, db: AsyncSession, make_user, auth_as, monkeypatch
):
    """Espelho atrasado: alguém já mexeu no Bling. Não toca na situação."""
    auth_as(await make_user(permissions=_margem_permissions()))
    fake = FakeDegrau(situacao=21)
    await _seed_degrau(db, monkeypatch, fake)

    response = await _aprovar(client)

    assert response.status_code == 200
    assert fake.get_calls == [111] and fake.calls == []
    assert await _pedido(db) == ("9", "Aprovado")


async def test_degrau_com_nota_no_bling_nao_recebe_patch(
    client, db: AsyncSession, make_user, auth_as, monkeypatch
):
    """Com nota no Bling o pedido não volta para Em aberto (segunda nota)."""
    auth_as(await make_user(permissions=_margem_permissions()))
    fake = FakeDegrau(nf_id=555)
    await _seed_degrau(db, monkeypatch, fake)

    response = await _aprovar(client)

    assert response.status_code == 200
    assert fake.calls == []
    assert await _pedido(db) == ("9", "Aprovado")


async def test_degrau_com_bling_fora_nao_aprova_em_silencio(
    client, db: AsyncSession, make_user, auth_as, monkeypatch
):
    """Leitura do Bling falhou: erro na tela, nada aprovado, e o fallback
    local_only da tela cai no mesmo erro."""
    auth_as(await make_user(permissions=_margem_permissions()))
    fake = FakeDegrau(leitura_falha=True)
    await _seed_degrau(db, monkeypatch, fake)

    response = await _aprovar(client)

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "bling_patch_failed"
    assert fake.calls == []
    assert await _pedido(db) == ("9", "Pendente")


async def test_nao_segura_margem_baixa_com_condicao_de_venda(db: AsyncSession):
    """Condição de venda do produto (Produtos 2): o robô herda a exceção por import de
    _ATTENTION_MARGEM_SQL — margem baixa DENTRO do período do produto não é segurada
    (Eduardo 01/09: "está com margem negativa, aprova"); fora dele, segura normalmente.
    M-499 (05/12/2026): era a Condição Especial do segmento, que deixou de existir."""
    db.add_all(
        [
            ProdutoCondicaoEspecial(
                sku_base=f"sku-{pedido}",
                pedido_de=date(2026, 8, 15),
                pedido_ate=date(2026, 8, 25),
                piso=None,  # aprova qualquer margem no período
            )
            for pedido in ("291690", "291691")
        ]
    )
    await db.commit()
    # Dentro da janela (21/08) → intocado; fora (01/08) → segurado.
    await _seed_pedido(
        db,
        pedido="291690",
        bling_id=601,
        data=datetime(2026, 8, 21, 12, tzinfo=UTC),
    )
    await _seed_pedido(
        db,
        pedido="291691",
        bling_id=602,
        data=datetime(2026, 8, 1, 12, tzinfo=UTC),
    )
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert fake.situacao_calls == [(602, 83955)]
    snap_isento = await _snapshot(db, "291690")
    assert snap_isento["situacao"] == "6"
    assert snap_isento["bling_status_margem"] is None


async def test_hold_por_margem_pergunta_no_threema_so_com_o_link_de_aprovar(
    db: AsyncSession, monkeypatch, robo_margem
):
    """Com destinatários na lista do Robô da Margem (Ouvidoria — a mesma que
    o modal Informar da Margem edita), o robô manda NA HORA uma mensagem por pedido com
    conta, motivo, margem vs mínima e lucro. Desde 02/12/2026 a margem baixa
    NÃO é reprovada: o aviso pergunta "aprovar?". Desde 04/12/2026 só leva o
    link de aprovar (dono: "tira a opção de reprovar"). Sem cadastro, nada é enviado —
    coberto pelos demais testes, que rodam sem config e sem fake."""
    from app.services import threema

    await _seed_pedido(
        db,
        pedido="291670",
        bling_id=111,
        plataforma="ml",
        loja="Loja ML",
        lucro=-15.5,
    )
    await robo_margem(lista="AAAA1111,BBBB2222")
    await db.commit()

    enviados: list[tuple[str, list[str]]] = []

    class _FakeThreema:
        def __init__(self, *a: object, **k: object) -> None: ...

        async def send_to_all(self, msg: str, recipients: list[str]) -> dict:
            enviados.append((msg, list(recipients)))
            return {"sent": list(recipients), "failed": []}

    monkeypatch.setattr(threema, "ThreemaClient", _FakeThreema)

    res = await margem_auto_hold.run(db, client=FakeBling(), hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert len(enviados) == 1
    msg, recipients = enviados[0]
    assert recipients == ["AAAA1111", "BBBB2222"]
    assert "reprovado automaticamente" not in msg
    linhas = msg.splitlines()
    assert linhas[:7] == [
        "DaVinci — Margem: pedido segurado — aprovar?",
        "Pedido 291670 — ml Loja ML",
        # 02/12/2026: a pergunta leva o SKU (produto/SKU) — o seed não tem
        # nome de produto, só o SKU.
        "SKU: sku-291670",
        "Motivo: margem abaixo do mínimo",
        "Margem: 5% (mínimo 10%)",
        "Lucro: R$ -15,50",
        "Segurado para análise por margem abaixo da mínima — situação movida para "
        "Aguardando Cancelamento. Aprovar devolve o pedido ao fluxo.",
    ]
    # O link público: o token valida de volta pro MESMO pedido e só aprova
    # (o exp muda a cada run, então não dá pra fixar a URL).
    from app.services import aprovar_link

    pre_aprovar = "Aprovar pelo celular: http://localhost:3000/api/aprovar/"
    assert linhas[7].startswith(pre_aprovar)
    t_aprovar = linhas[7].removeprefix(pre_aprovar)
    assert aprovar_link.validar_token(t_aprovar) == "291670"
    assert aprovar_link.validar_token(t_aprovar, acao="reprovar") is None
    assert len(linhas) == 8
    assert "reprovar" not in msg.lower()


async def test_hold_por_saldo_divergente_mantem_o_aviso_de_antes(
    db: AsyncSession, monkeypatch, robo_margem
):
    """02/12/2026 mexeu só na margem baixa: o hold por saldo divergente segue
    com o aviso de sempre ("segurado para análise", só o link de aprovar) e
    sem a marca de margem na auditoria (a revisão de hora em hora não o
    solta)."""
    await _seed_pedido(
        db, pedido="291680", bling_id=180, margem_baixa=False, saldo_gap=True,
        plataforma="amazon", loja="Amazon kfa",
    )
    await robo_margem(lista="AAAA1111")
    await db.commit()
    enviados = _capturar_threema(monkeypatch)
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert "(saldo divergente)" in fake.put_bodies[0][1]["observacoes"]
    assert await _bling_order(db, 180) == ("83955", "Pendente")
    assert [a["acao"] for a in await _audits(db, "291680")] == ["situacao"]
    assert len(enviados) == 1
    linhas = enviados[0].splitlines()
    assert linhas[0] == "DaVinci — Margem: pedido segurado para análise"
    assert linhas[-2] == (
        "Situação movida para Aguardando Cancelamento. Aprovar devolve o pedido ao fluxo."
    )
    assert linhas[-1].startswith("Aprovar pelo celular: http://localhost:3000/api/aprovar/")
    assert "reprovar" not in enviados[0].lower()
    # A linha do SKU é só da pergunta da margem baixa: este aviso fica igual.
    assert "SKU:" not in enviados[0]


async def test_hold_falha_no_threema_nao_desfaz_o_hold(
    db: AsyncSession, monkeypatch, robo_margem
):
    """O aviso é acessório: Threema fora do ar não desfaz nem conta contra o
    hold — o pedido fica segurado e o run reporta sucesso."""
    from app.services import threema

    await _seed_pedido(db, pedido="291670", bling_id=111)
    await robo_margem(lista="AAAA1111")
    await db.commit()

    class _Boom:
        def __init__(self, *a: object, **k: object) -> None: ...

        async def send_to_all(self, msg: str, recipients: list[str]) -> dict:
            raise RuntimeError("threema fora do ar")

    monkeypatch.setattr(threema, "ThreemaClient", _Boom)

    res = await margem_auto_hold.run(db, client=FakeBling(), hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    snap = await _snapshot(db, "291670")
    assert snap["situacao"] == "83955"
    assert snap["bling_status_margem"] == "Pendente"


# ---- margem negativa (Eduardo 02/09: reprovava direto; de 11/09 a 02/12/2026
# toda margem abaixo da mínima reprovava; desde 02/12/2026 só segura) ----


async def test_margem_negativa_tambem_so_segura(db: AsyncSession):
    """Margem NEGATIVA abaixo da mínima: desde 02/12/2026 é como qualquer
    margem baixa — pino 'Pendente' (bling_orders + snapshot), recado
    "segurado para análise" com os números + 83955, e a auditoria registra
    situação E a marca de margem como ação do robô."""
    await _seed_pedido(db, pedido="291670", bling_id=111, margem=-0.05)
    fake = FakeBling(observacoes="obs antiga")

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    obs = fake.put_bodies[0][1]["observacoes"]
    assert obs.startswith(
        "21/08 - Margem DaVinci: pedido segurado para análise (margem -5% abaixo da mínima 10%)"
    )
    assert "reprovado" not in obs
    assert fake.situacao_calls == [(111, 83955)]
    order = (
        await db.execute(
            text("SELECT situacao, status FROM bling_orders WHERE bling_id = 111")
        )
    ).one()
    assert tuple(order) == ("83955", "Pendente")
    snap = await _snapshot(db, "291670")
    assert snap["situacao"] == "83955"
    assert snap["bling_status_margem"] == "Pendente"
    # Auditoria (ordem por ação: os dois registros saem no mesmo commit).
    audits = sorted(await _audits(db, "291670"), key=lambda a: a["acao"])
    assert audits == [
        {
            "acao": "situacao",
            "valor_antigo": "6",
            "valor_novo": "83955",
            "origem": "margens_auto",
            "mudado_por": None,
        },
        {
            "acao": "status",
            "valor_antigo": None,
            "valor_novo": "Pendente",
            "origem": "margens_auto",
            "mudado_por": None,
        },
    ]


async def test_margem_baixa_segurada_fica_na_aba_pendentes(
    client, db: AsyncSession, make_user, auth_as
):
    """02/12/2026: o segurado por margem baixa (83955 + 'Pendente') FICA na
    listagem e na aba Pendentes (antes, reprovado, sumia) — a pessoa decide
    ali. A aba Buscar pedido continua achando também."""
    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    await _seed_pedido(db, pedido="291670", bling_id=111, margem=-0.05)
    await margem_auto_hold.run(db, client=FakeBling(), hoje=HOJE)

    response = await client.get("/api/margens/marketplace")
    assert response.status_code == 200
    itens = response.json()["items"]
    assert {item["pedido_bling"] for item in itens} == {"291670"}
    assert itens[0]["status"] == "Pendente"

    response = await client.get("/api/margens/marketplace?status=Pendente")
    assert response.status_code == 200
    assert {item["pedido_bling"] for item in response.json()["items"]} == {"291670"}

    response = await client.get("/api/margens/marketplace?status=Reprovado")
    assert response.status_code == 200
    assert response.json()["items"] == []

    response = await client.get("/api/margens/marketplace/lookup?pedido=291670")
    assert response.status_code == 200
    assert [i["pedido_bling"] for i in response.json()["items"]] == ["291670"]


async def test_filtro_status_reprovado_mostra_o_que_a_triagem_esconde(
    client, db: AsyncSession, make_user, auth_as
):
    """Eduardo (09/09): "filtro pelo status para ver os reprovados não aparece
    nada". Reprovar é o que joga o pedido em 83955 → 12 Cancelado, as duas
    situações que a triagem exclui — então o recorte por situação escondia 100%
    do que o filtro procura. Com status=Reprovado a situação não filtra: a aba
    mostra os reprovados dos últimos 30 dias e "todas situações" traz o resto.
    O default (sem status) continua escondendo tudo isso."""
    user = await make_user(permissions=_margem_permissions())
    auth_as(user)
    agora = datetime.now(UTC)
    await _seed_pedido(db, pedido="500", bling_id=500)  # em aberto, sem decisão
    await _seed_pedido(db, pedido="501", bling_id=501, situacao="83955", status="Reprovado")
    await _seed_pedido(db, pedido="502", bling_id=502, situacao="12", status="Reprovado")
    await _seed_pedido(
        db,
        pedido="503",
        bling_id=503,
        situacao="12",
        status="Reprovado",
        data=agora - timedelta(days=60),
    )

    async def pedidos(qs: str) -> set[str]:
        r = await client.get(f"/api/margens/marketplace{qs}")
        assert r.status_code == 200, r.text
        return {i["pedido_bling"] for i in r.json()["items"]}

    # Sem filtro de status: a triagem segue escondendo os reprovados.
    assert await pedidos("") == {"500"}
    # Com o filtro: aparecem os reprovados recentes, em qualquer situação.
    assert await pedidos("?status=Reprovado") == {"501", "502"}
    # "todas situações" tira também o recorte de 30 dias.
    assert await pedidos("?status=Reprovado&situacao=all") == {"501", "502", "503"}
    # E o filtro continua sendo por decisão gravada: pendente não entra.
    assert "500" not in await pedidos("?status=Reprovado&situacao=all")


async def test_margem_negativa_acima_da_minima_negativa_nao_segura(db: AsyncSession):
    """Régua negativa (-15%): margem -11% ≥ -15% não é pendência nenhuma
    (nada acontece); -20% < -15% segura (02/12/2026).

    M-506 (05/12/2026): a régua era a mínima antiga da Queima de estoque
    (v.margem_minima = -0,15), que não decide mais — a mínima é a da conta da
    Tabela de Preços, que só aceita de 0 a 100%. A régua negativa que existe
    hoje é o piso da Condição de venda do produto: piso -15% no período, com a
    conta de 10% de sempre."""
    db.add_all(
        [
            ProdutoCondicaoEspecial(
                sku_base=f"sku-{pedido}",
                pedido_de=date(2026, 8, 15),
                pedido_ate=date(2026, 8, 25),
                piso=Decimal("-0.15"),
            )
            for pedido in ("401", "402")
        ]
    )
    await db.commit()
    no_periodo = datetime(2026, 8, 21, 12, tzinfo=UTC)
    await _seed_pedido(db, pedido="401", bling_id=401, margem=-0.11, data=no_periodo)
    await _seed_pedido(db, pedido="402", bling_id=402, margem=-0.20, data=no_periodo)
    fake = FakeBling()

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert fake.situacao_calls == [(402, 83955)]
    snap = await _snapshot(db, "401")
    assert snap["situacao"] == "6"
    assert snap["bling_status_margem"] is None


async def test_margem_negativa_avisa_threema_perguntando(
    db: AsyncSession, monkeypatch, robo_margem
):
    """Margem negativa: o aviso PERGUNTA (02/12/2026) — segurado, aprovar ou
    reprovar —, com os mesmos números (margem vs mínima, lucro) e os dois
    links."""
    from app.services import threema

    await _seed_pedido(
        db,
        pedido="291670",
        bling_id=111,
        margem=-0.05,
        plataforma="ml",
        loja="Loja ML",
        lucro=-61.6,
    )
    await robo_margem(lista="AAAA1111")
    await db.commit()

    enviados: list[str] = []

    class _FakeThreema:
        def __init__(self, *a: object, **k: object) -> None: ...

        async def send_to_all(self, msg: str, recipients: list[str]) -> dict:
            enviados.append(msg)
            return {"sent": list(recipients), "failed": []}

    monkeypatch.setattr(threema, "ThreemaClient", _FakeThreema)

    res = await margem_auto_hold.run(db, client=FakeBling(), hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    linhas = enviados[0].splitlines()
    assert linhas[:7] == [
        "DaVinci — Margem: pedido segurado — aprovar?",
        "Pedido 291670 — ml Loja ML",
        "SKU: sku-291670",
        "Motivo: margem abaixo do mínimo",
        "Margem: -5% (mínimo 10%)",
        "Lucro: R$ -61,60",
        "Segurado para análise por margem abaixo da mínima — situação movida para "
        "Aguardando Cancelamento. Aprovar devolve o pedido ao fluxo.",
    ]
    from app.services import aprovar_link

    pre_aprovar = "Aprovar pelo celular: http://localhost:3000/api/aprovar/"
    assert aprovar_link.validar_token(linhas[7].removeprefix(pre_aprovar)) == "291670"
    assert len(linhas) == 8


# ---- alerta de margem fora do normal (> 60%, Eduardo 02/09) ----


async def test_alerta_margem_alta_avisa_uma_vez(db: AsyncSession, monkeypatch, robo_margem):
    """Margem > 60% em pedido "Em aberto": UM alerta no Threema por pedido
    (dedup pela auditoria — segundo tick não repete) e o pedido fica
    intocado. 55% não alerta."""
    from app.services import threema

    await _seed_pedido(
        db,
        pedido="501",
        bling_id=501,
        margem_baixa=False,
        margem=0.75,
        plataforma="ml",
        loja="Loja ML",
        lucro=350.0,
    )
    await _seed_pedido(db, pedido="502", bling_id=502, margem_baixa=False, margem=0.55)
    await robo_margem(lista="AAAA1111", margem_alta=True)
    await db.commit()

    enviados: list[str] = []

    class _FakeThreema:
        def __init__(self, *a: object, **k: object) -> None: ...

        async def send_to_all(self, msg: str, recipients: list[str]) -> dict:
            enviados.append(msg)
            return {"sent": list(recipients), "failed": []}

    monkeypatch.setattr(threema, "ThreemaClient", _FakeThreema)

    res = await margem_auto_hold.run(db, client=FakeBling(), hoje=HOJE)

    from app.services import aprovar_link

    assert res == {"held": 0, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 1}
    assert enviados == [
        "DaVinci — Margem: margem fora do normal\n"
        "Pedido 501 — ml Loja ML\n"
        "Motivo: margem fora do normal (acima de 60%)\n"
        "Margem: 75%\n"
        "Lucro: R$ 350,00\n"
        "Nada foi alterado no pedido — margem alta assim geralmente é "
        "custo errado. Confira o cadastro do produto.\n"
        # Sem ação de aprovar; o link abre o pedido na aba Margem (03/09).
        f"Ver no DaVinci: {aprovar_link.url_margem('501')}"
    ]
    assert aprovar_link.url_margem("501").endswith("/margem?pedido=501")
    # Pedido intocado: o alerta é só informação (nem situação, nem status).
    snap = await _snapshot(db, "501")
    assert snap["situacao"] == "6"
    assert snap["bling_status_margem"] is None
    assert await _audits(db, "501") == [
        {
            "acao": "alerta_margem_alta",
            "valor_antigo": None,
            "valor_novo": "75.0%",
            "origem": "margens_auto",
            "mudado_por": None,
        }
    ]

    res2 = await margem_auto_hold.run(db, client=FakeBling(), hoje=HOJE)
    assert res2 == {"held": 0, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert len(enviados) == 1


async def test_alerta_margem_alta_sem_destinatarios_nao_marca(db: AsyncSession):
    """Sem cadastro margem_auto: nada enviado E nada gravado — quando
    cadastrarem, o pedido ainda "Em aberto" alerta no próximo tick."""
    await _seed_pedido(db, pedido="501", bling_id=501, margem_baixa=False, margem=0.75)

    res = await margem_auto_hold.run(db, client=FakeBling(), hoje=HOJE)

    assert res == {"held": 0, "reprovados": 0, "pulados": 0, "failed": 0, "alertas": 0}
    assert await _audits(db, "501") == []


async def test_alerta_margem_alta_desligado_por_padrao(
    db: AsyncSession, monkeypatch, robo_margem
):
    """12/11/2026 (Vinicius: "essa margem muito alta eu queria desativar por enquanto"):
    a caixinha "Avisar margem fora do normal" nasce desligada — nada vai pro Threema e
    nada é gravado (ligar de novo avisa o que estiver alto naquela hora)."""
    await _seed_pedido(db, pedido="501", bling_id=501, margem_baixa=False, margem=0.75)
    await robo_margem(lista="AAAA1111")
    enviados = _capturar_threema(monkeypatch)

    res = await margem_auto_hold.run(db, client=FakeBling(), hoje=HOJE)

    assert res["alertas"] == 0 and enviados == []
    assert await _audits(db, "501") == []


# ---- situação conferida AO VIVO antes de segurar (02/10, caso 291997) ----


def _capturar_threema(monkeypatch) -> list[str]:
    """Troca o cliente Threema por um que só guarda as mensagens enviadas."""
    from app.services import threema

    enviados: list[str] = []

    class _FakeThreema:
        def __init__(self, *a: object, **k: object) -> None: ...

        async def send_to_all(self, msg: str, recipients: list[str]) -> dict:
            enviados.append(msg)
            return {"sent": list(recipients), "failed": []}

    monkeypatch.setattr(threema, "ThreemaClient", _FakeThreema)
    return enviados


async def _bling_order(db: AsyncSession, bling_id: int) -> tuple:
    return tuple(
        (
            await db.execute(
                text("SELECT situacao, status FROM bling_orders WHERE bling_id = :b"),
                {"b": bling_id},
            )
        ).one()
    )


@pytest.mark.parametrize(
    ("situacao_bling", "nome"),
    [(83955, "Aguardando Cancelamento"), (12, "Cancelado")],
)
async def test_nao_segura_se_bling_nao_esta_em_aberto(
    db: AsyncSession, monkeypatch, robo_margem, situacao_bling: int, nome: str
):
    """Caso 291997 (24/08): pino 'Pendente' gravado e snapshot ainda em Em
    aberto, mas o Bling já tinha o pedido em outra situação (83955 por falta
    de estoque, cancelado...) — o robô segurava de novo e gravava outra
    trilha `margens_auto` 6→83955. Agora o GET ao vivo manda: zero PUT, zero
    PATCH, zero trilha e nenhum Threema; bling_orders e snapshot ganham a
    situação do Bling (o pino fica como estava) e o pedido sai dos
    candidatos. O vizinho em Em aberto no mesmo tick é segurado normalmente."""
    await _seed_pedido(db, pedido="291997", bling_id=111, status="Pendente")
    await _seed_pedido(db, pedido="291998", bling_id=222)
    await robo_margem(lista="AAAA1111")
    await db.commit()
    enviados = _capturar_threema(monkeypatch)
    fake = FakeBling(situacoes={111: situacao_bling})

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 1, "reprovados": 0, "pulados": 1, "failed": 0, "alertas": 0}
    assert fake.get_calls == [111, 222]
    # Nada foi ao Bling pelo 291997: nem recado, nem situação.
    assert [bid for bid, _ in fake.put_bodies] == [222]
    assert fake.situacao_calls == [(222, 83955)]
    assert await _audits(db, "291997") == []
    # Espelhos corrigidos pelo que o Bling disse; o pino não é tocado.
    assert await _bling_order(db, 111) == (str(situacao_bling), "Pendente")
    snap = await _snapshot(db, "291997")
    assert (snap["situacao"], snap["situacao_nome"], snap["bling_status_margem"]) == (
        str(situacao_bling),
        nome,
        "Pendente",
    )
    # Threema só do pedido que o robô de fato segurou.
    assert len(enviados) == 1
    assert "Pedido 291998" in enviados[0]

    # Próximo tick: o espelho corrigido já não é candidato — nem GET.
    fake2 = FakeBling(situacao=situacao_bling)
    res2 = await margem_auto_hold.run(db, client=fake2, hoje=HOJE)
    assert res2["pulados"] == 0
    assert fake2.get_calls == []


async def test_get_sem_situacao_nao_apaga_o_espelho(db: AsyncSession):
    """GET ao vivo sem `situacao` (resposta incompleta): não dá pra afirmar
    que o pedido está Em aberto, então o robô não segura — mas também não
    grava vazio no espelho. Fica tudo como estava e o próximo tick confere de
    novo (e segura, se o Bling disser Em aberto)."""
    await _seed_pedido(db, pedido="291670", bling_id=111)
    fake = FakeBling(situacao=None)

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 0, "reprovados": 0, "pulados": 1, "failed": 0, "alertas": 0}
    assert fake.get_calls == [111]
    assert fake.put_bodies == [] and fake.situacao_calls == []
    assert await _audits(db, "291670") == []
    assert await _bling_order(db, 111) == ("6", None)
    snap = await _snapshot(db, "291670")
    assert (snap["situacao"], snap["situacao_nome"], snap["bling_status_margem"]) == (
        "6",
        "Em aberto",
        None,
    )

    fake2 = FakeBling()
    res2 = await margem_auto_hold.run(db, client=fake2, hoje=HOJE)
    assert res2["held"] == 1
    assert fake2.situacao_calls == [(111, 83955)]


async def test_ja_estava_nao_grava_pino_nem_trilha(db: AsyncSession, monkeypatch, robo_margem):
    """O GET disse Em aberto, mas entre o PUT do recado e o PATCH alguém pôs o
    pedido em 83955 (ex.: o sweep de NF por falta de estoque) e o Bling
    respondeu "a venda possui a mesma situação" (False). O hold não é do robô:
    nada de pino nem trilha `margens_auto` e nada de Threema — só o espelho
    acompanha o Bling. O recado nas Observações já tinha ido no passo 1 (o
    painel não o mostra como observação da equipe). Entre o GET e o PUT é o
    risco conhecido do docstring do módulo (o PUT leva a situação do GET)."""
    await _seed_pedido(db, pedido="291670", bling_id=111)
    await robo_margem(lista="AAAA1111")
    await db.commit()
    enviados = _capturar_threema(monkeypatch)
    fake = FakeBling(ja_estava_for={111})

    res = await margem_auto_hold.run(db, client=fake, hoje=HOJE)

    assert res == {"held": 0, "reprovados": 0, "pulados": 1, "failed": 0, "alertas": 0}
    assert len(fake.put_bodies) == 1
    assert fake.situacao_calls == [(111, 83955)]
    assert await _audits(db, "291670") == []
    assert await _bling_order(db, 111) == ("83955", None)
    snap = await _snapshot(db, "291670")
    assert (snap["situacao"], snap["situacao_nome"], snap["bling_status_margem"]) == (
        "83955",
        "Aguardando Cancelamento",
        None,
    )
    assert enviados == []


async def test_aprovar_segurado_com_a_direta_recusada_sem_passar_do_9_avisa_que_continua(
    client, db: AsyncSession, make_user, auth_as, monkeypatch
):
    """M-174: a direta recusada e o 9 também: a mensagem diz que o pedido continua em
    Aguardando Cancelamento (não "ficou em Atendido")."""
    auth_as(await make_user(permissions=_margem_permissions()))

    class FakeRecusaTudo(FakeDegrau):
        async def update_order_situacao(self, bling_id: int, situacao_id: int) -> None:
            self.calls.append((bling_id, situacao_id))
            request = httpx.Request("PATCH", "https://bling.test")
            response = httpx.Response(
                400, json={"error": {"message": "recusado"}}, request=request
            )
            raise httpx.HTTPStatusError("400", request=request, response=response)

    fake = FakeRecusaTudo(situacao=83955)
    await _seed_degrau(db, monkeypatch, fake, situacao="83955")

    response = await _aprovar(client)

    assert response.status_code == 502
    assert fake.calls == [
        (111, margens_router.SITUACAO_APROVADO),
        (111, margens_router.SITUACAO_ATENDIDO),
    ]
    msg = response.json()["detail"]["message"]
    assert "continua em Aguardando Cancelamento" in msg and "recusado" in msg
    assert await _pedido(db) == ("83955", "Pendente")
