"""M-365 (03/12/2026): o Flex de cada conta pela tag de envio dela — só calcula e registra.

- Chave: nasce "desligado" (valor errado também) e, assim, nem toca no banco; decisão e escrita do
  robô de hoje iguais em qualquer valor dela.
- A prova: com a tag .sp e a cidade São Bernardo do Campo, a decisão é a de hoje, anúncio por
  anúncio — na regra pura e no banco, contra o que o próprio robô grava.
- Itens 4 a 9 do pedido: quem entra e por que não; a Cidade; o produto em cada tag (.pi, .cd, .dv);
  mala sem tag, celular sem tag, kits, tags misturadas; a conta que o robô não move hoje.
- Observar: só as duas tabelas próprias mudam; até 400 leituras, que esperam a rodada do robô; erro
  é só log. Sem as tabelas, ou todas as contas em "—": nada.
Nenhuma chamada externa: clientes falsos.
"""

from __future__ import annotations

import asyncio
import itertools
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
import structlog
from sqlalchemy import delete, select, text, update

from app import worker
from app.config import get_settings
from app.models import (
    Base,
    BlingKitComponent,
    FlexAnuncioEstado,
    FlexConta,
    FlexTagConta,
    FlexTagLeitura,
    Integration,
    IntegrationPlatform,
    Product,
    ProductCategory,
    ProductLink,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoTagCidade,
    StoreInfo,
    StoreInfoFlex,
)
from app.security.cipher import encrypt_json
from app.services import flex_config, flex_motor, flex_tag_conta
from app.services.flex_local import TagDaConta
from app.services.flex_motor import Anuncio, ConfigFlex, SaldoSp, Variacao
from app.services.marketplaces.flex_api import REPETIR, ResultadoFlex
from tests.test_flex_motor import FakeML, FakeShopee

SBC = "São Bernardo do Campo"
CATEGORIAS = {"Celular": 1, "Mala": 2, "Mala Kit": 3, "Eletro": 4}
SP = TagDaConta(cidade=SBC, lote="sp")


# ---- A chave ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("valor", "vale"),
    [
        ("desligado", "desligado"),
        ("observar", "observar"),
        (" Observar ", "observar"),
        ("ativo", "ativo"),
        ("", "desligado"),
        ("piloto", "desligado"),
        ("ligado", "desligado"),
        (None, "desligado"),
    ],
)
def test_chave(monkeypatch, valor, vale):
    monkeypatch.setattr(get_settings(), "flex_tag_por_conta", valor)
    assert flex_config.tag_por_conta() == vale


def test_chave_nasce_desligada():
    assert type(get_settings()).model_fields["flex_tag_por_conta"].default == "desligado"


async def test_desligada_nao_toca_no_banco_nem_na_api(monkeypatch):
    def nao(*a, **k):
        raise AssertionError("desligada não lê nada")

    monkeypatch.setattr(get_settings(), "flex_tag_por_conta", "desligado")
    monkeypatch.setattr(flex_tag_conta, "session_scope", nao)
    monkeypatch.setattr(flex_tag_conta, "calcular", nao)
    monkeypatch.setattr(flex_tag_conta.flex_local, "carregar", nao)
    monkeypatch.setattr(flex_motor, "montar_cliente", nao)
    await worker.flex_tag_conta_tick({})
    await flex_tag_conta.observar()


def test_cron_de_hora_em_hora_fora_da_rodada_do_robo():
    cron = next(
        c for c in worker.WorkerSettings.cron_jobs if c.coroutine is worker.flex_tag_conta_tick
    )
    assert (cron.minute, cron.hour, cron.run_at_startup) == (36, None, False)
    # A de 15 min dura de 4 a 8: a anterior já acabou e a seguinte não começou.
    assert all(not 0 <= 36 - m < 9 and not 0 <= m - 36 < 5 for m in worker._minutos_flex())


# ---- A regra pura: com .sp e São Bernardo, a decisão é a de hoje ---------------------------------

SKUS = [
    "dg010.sp", "dg010.ci", "dg010.pi", "dg053.ra+a001.ra", "dg053.sp+a001.sp", "dg053.ci+x1",
    "dg053.ci+a001.sp", "b025.12", "b025.12+b002.18", "b002.12.18", "a019.cd", "a019.cd+a001.cd",
    "z2827.us", "a050", "a050.dv", "fake.sp", "", None, "DG010.SP", "dg010.sp + a001.sp", "x1+x2",
]  # fmt: skip


def test_prova_pura_com_sp_e_sao_bernardo_e_identico():
    """Cada código × saldo × estado × quem ligou × kits × limite por família."""
    conta = uuid.uuid4()
    comparados = 0
    for kits, limite in itertools.product((False, True), (0, 2)):
        cfg = ConfigFlex(kits=kits, max_anuncios_por_familia=limite)
        for sku in SKUS:
            assert flex_motor.analisar_sku(sku, kits=kits) == flex_motor.analisar_sku(
                sku, kits=kits, tag=SP
            )
            itens, demanda = [(sku, 2), ("dg010.sp", 1)], {"dg010": 2, "a001": 1, "b025": 3}
            assert flex_motor._demanda_no_sp(itens) == flex_motor._demanda_no_sp(itens, SP)
            assert flex_motor._pendentes(sku or "", demanda) == flex_motor._pendentes(
                sku or "", demanda, SP
            )
        for estoque in (None, 0, 1, 2, 3, 50):
            anuncios = [
                Anuncio(
                    conta,
                    f"{i}",
                    plataforma,
                    variacoes=tuple(
                        Variacao(sku=s, ativo=ativo, estoque_publicado=pub) for s in skus
                    ),
                    observado=observado,
                    ligado_pelo_davinci=nosso,
                    pode_ligar=plataforma == "ml",
                )
                for i, (skus, plataforma, observado, nosso, ativo, pub) in enumerate(
                    itertools.product(
                        [(s,) for s in SKUS] + [("dg010.sp", "dg053.ci"), ("dg010.pi", "b025.12")],
                        ("ml", "shopee"),
                        (None, "ligado", "desligado"),
                        (False, True),
                        (True, False),
                        (5, 0),
                    )
                )
            ]
            alvos = flex_motor._skus_sp(anuncios, cfg)
            assert alvos == flex_motor._skus_sp(anuncios, cfg, SP)
            saldos = {s: SaldoSp(s, estoque, pendentes=1) for s in alvos}
            hoje = flex_motor.decidir_lote(anuncios, saldos, cfg)
            assert hoje == flex_motor.decidir_lote(anuncios, saldos, cfg, SP)
            comparados += len(hoje)
    assert comparados > 20_000


@pytest.mark.parametrize(
    ("sku", "tag", "produto"),
    [
        # O mesmo número com a tag da conta; o código do anúncio em qualquer lote de venda.
        ("dg010.sp", "pi", "dg010.pi"),
        ("dg010.ci+a001.ci", "pi", "dg010.pi+a001.pi"),
        ("dg010.sp", "dv", "dg010.dv"),
        ("dg010.dv", "dv", "dg010.dv"),
        ("a019.cd", "cd", "a019.cd"),
        ("a019.ra", "cd", "a019.cd"),
        # Mala sem tag no .cd: o próprio código; no kit, peça a peça.
        ("b025.12", "cd", "b025.12"),
        ("b025.12+b002.18", "cd", "b025.12+b002.18"),
        ("b025.12+a019.cd", "cd", "b025.12+a019.cd"),
        # Sem produto na tag.
        ("a019.cd", "sp", None),
        ("a019.cd", "dv", None),
        ("a050", "cd", None),
        ("z2827.us", "cd", None),
        ("b025.12", "dv", None),
        ("b025.12+a050", "cd", None),
        ("b025.12+a001.sp", "cd", None),
        ("dg010.sp+a001.ci", "dv", None),
    ],
)
def test_produto_da_conta(sku, tag, produto):
    sem_tag = frozenset({"b025.12", "b002.18"} if tag == "cd" else ())
    da_conta = TagDaConta(lote=tag, sem_tag=sem_tag)
    r = flex_motor.analisar_sku(sku, kits=True, tag=da_conta)
    assert (None if isinstance(r, str) else r[1]) == produto


def test_lotes_e_tags_fixas_nao_mudaram():
    from app.services.estoque_familia import LOTES_DE_VENDA
    from app.services.sku_tags import SUFFIX_TAGS

    assert frozenset({"ci", "ra", "sa", "pi", "sp"}) == LOTES_DE_VENDA
    assert set(SUFFIX_TAGS) >= LOTES_DE_VENDA and "dv" not in SUFFIX_TAGS


# ---- No banco --------------------------------------------------------------------------------


class Cenario:
    """Monta contas, produtos e anúncios. `ml`/`shopee`: as plataformas de mentira."""

    def __init__(self, db, dono, monkeypatch):
        self.db, self.dono, self.mp = db, dono, monkeypatch
        self.tags: dict[str, uuid.UUID] = {}
        self.produtos: dict[str, Product] = {}
        self.iid: dict[str, uuid.UUID] = {}
        self.ml, self.shopee = FakeML(), FakeShopee({})
        self._n = 0

    async def tag(self, nome, cidade=None):
        t = ProdutoCadastro(tipo_id=self.tipo, nome=nome)
        self.db.add(t)
        await self.db.flush()
        self.tags[nome] = t.id
        if cidade:
            self.db.add(ProdutoTagCidade(produto_cadastro_id=t.id, cidade=cidade))

    async def conta(
        self, nome, tag, plataforma="ml", *, origem=SBC, ativo=True, integracao=None, fk=True,
        **loja,
    ):  # fmt: skip
        """`integracao`: False = sem; nome = a de outra conta; None = uma nova, na lista do Flex.
        `fk`: a conta guarda o id da integração (na maioria é só o mesmo nome)."""
        iid = self.iid.get(integracao) if integracao else None
        if integracao is None:
            p = IntegrationPlatform.ML if plataforma == "ml" else IntegrationPlatform.SHOPEE
            credenciais = encrypt_json({"access_token": "t", "shop_id": "1"})
            integ = Integration(user_id=self.dono, platform=p, name=nome, credentials=credenciais)
            self.db.add(integ)
            await self.db.flush()
            iid, agora = integ.id, datetime.now(UTC)
            self.db.add(
                FlexConta(
                    integration_id=iid,
                    plataforma=plataforma,
                    flex_ativo=ativo,
                    status="in" if ativo else "out",
                    lido_em=agora,
                    origem_cidade=origem if plataforma == "ml" else None,
                    origem_lida_em=agora if origem and plataforma == "ml" else None,
                    descoberta_em=agora,
                    descoberta_ok=True,
                )
            )
            contas = [c for c in get_settings().flex_contas.split(",") if c]
            self.mp.setattr(get_settings(), "flex_contas", ",".join([*contas, str(iid)]))
        self.iid[nome] = iid
        s = StoreInfo(
            user_id=self.dono,
            platform=plataforma,
            account_name=nome,
            integration_id=iid if fk else None,
            **loja,
        )
        self.db.add(s)
        await self.db.flush()
        if tag:
            self.db.add(StoreInfoFlex(store_info_id=s.id, flex_tag_id=self.tags[tag]))
        return s.id

    async def produto(self, sku, stock, categoria="Celular", *, situacao="A", formato="S", de=()):
        self._n += 1
        p = Product(
            user_id=self.dono,
            sku=sku,
            name=sku,
            stock=stock,
            situacao=situacao,
            formato=formato,
            category=str(CATEGORIAS.get(categoria, categoria)) if categoria else None,
            bling_product_id=1000 + self._n,
        )
        self.db.add(p)
        await self.db.flush()
        self.produtos[sku] = p
        for peca in de:
            self.db.add(
                BlingKitComponent(
                    kit_bling_product_id=p.bling_product_id,
                    component_bling_product_id=self.produtos[peca].bling_product_id,
                )
            )

    async def anuncio(self, conta, ext, *skus, flex=None):
        """`flex`: como está na plataforma (None = não responde)."""
        iid = self.iid[conta]
        plataforma = (await self.db.get(Integration, iid)).platform
        for i, sku in enumerate(skus):
            self.db.add(
                ProductLink(
                    user_id=self.dono,
                    product_id=self.produtos[sku].id,
                    integration_id=iid,
                    platform=plataforma,
                    external_id=ext,
                    variation_id=str(i + 1) if len(skus) > 1 else None,
                    stock=10,
                )
            )
        if flex is None:
            return
        if plataforma == IntegrationPlatform.ML:
            self.ml.estado[ext] = flex
        else:
            self.shopee.canais[ext] = [{"logistic_id": 90022, "enabled": flex}]

    async def calcular(self) -> dict[str, flex_tag_conta.ContaTag]:
        await self.db.commit()
        self.db.expire_all()
        async with flex_tag_conta.session_scope() as s:
            return {c.conta: c for c in await flex_tag_conta.calcular(s)}

    async def decisao(self, conta, ext) -> flex_motor.Decisao:
        return next(
            a.decisao
            for a in (await self.calcular())[conta].anuncios
            if a.anuncio.external_id == ext
        )


@pytest.fixture
async def c(db, make_user, monkeypatch) -> AsyncIterator[Cenario]:
    cfg = get_settings()
    for chave, valor in {
        "flex_modo": "observar",
        "flex_contas": "",
        "flex_kits": True,
        "flex_n_liga": 3,
        "flex_n_desliga": 1,
        "flex_max_anuncios_por_familia": 0,
        "flex_shopee_escrita": True,
        "flex_shopee_canais": "90022",
        "flex_tag_por_conta": "observar",
    }.items():
        monkeypatch.setattr(cfg, chave, valor)
    monkeypatch.setattr(flex_motor, "_FOLGA_MODELOS_S", 0)
    x = Cenario(db, (await make_user()).id, monkeypatch)

    async def cliente(integ):
        return x.ml if integ.platform == IntegrationPlatform.ML else x.shopee

    monkeypatch.setattr(flex_motor, "montar_cliente", cliente)
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave="tag_envio")
    db.add(tipo)
    db.add_all(ProductCategory(bling_category_id=i, name=n) for n, i in CATEGORIAS.items())
    await db.flush()
    x.tipo = tipo.id
    for nome, cidade in {
        ".sp": SBC, ".cd": "Saltinho", ".pi": "Piracicaba", ".dv": "Diadema", ".ra": None
    }.items():  # fmt: skip
        await x.tag(nome, cidade)
    yield x
    await db.rollback()
    await db.execute(delete(BlingKitComponent))  # o conftest não limpa esta
    await db.commit()


async def _exemplo(c: Cenario) -> None:
    """O EXEMPLO do pedido: 2 contas do ML e 8 da Shopee em .sp; 4 de mala do ML em .cd. Só uma
    guarda o id da integração, como no banco de verdade."""
    for sku, stock, categoria in [
        ("dg010.sp", 16, "Celular"), ("dg010.pi", 24, "Celular"), ("dg010.ci", 5, "Celular"),
        ("dg020.sp", 2, "Celular"), ("dg020.ci", 9, "Celular"), ("dg030.ra", 9, "Celular"),
        ("dg030.sp", 0, "Celular"), ("a019.cd", 7, "Celular"), ("b025.12", 84, "Mala"),
        ("b002.12", 235, "Mala"), ("b002.18", 112, "Mala"),
    ]:  # fmt: skip
        await c.produto(sku, stock, categoria)
    await c.produto("b002.12.18", 112, "Mala Kit", formato="E", de=("b002.12", "b002.18"))
    for nome in ("atlas", "fiore"):
        await c.conta(nome, ".sp", fk=False)
        for i, (sku, flex) in enumerate(
            [("dg010.ci", False), ("dg010.sp", True), ("dg020.ci", True), ("dg020.sp", False),
             ("dg030.ra", True), ("a019.cd", True), ("b025.12", False), ("dg010.pi", None)]
        ):  # fmt: skip
            await c.anuncio(nome, f"MLB{nome}{i}", sku, flex=flex)
        await c.anuncio(nome, f"MLB{nome}9", "dg010.ci", "dg020.ci", flex=True)
    for n in range(8):
        await c.conta(f"loja{n}", ".sp", "shopee", fk=False)
        for i, flex in enumerate([("dg010.pi", False), ("dg020.sp", True), ("a019.cd", None)]):
            await c.anuncio(f"loja{n}", f"{n}{i}00", flex[0], flex=flex[1])
    for nome in ("poofy", "m1", "m2", "m3"):
        await c.conta(nome, ".cd", origem="SALTINHO - SP", fk=nome == "poofy")
        await c.anuncio(nome, f"MLB{nome}1", "b025.12", flex=True)
        await c.anuncio(nome, f"MLB{nome}2", "b002.12.18", flex=False)
        await c.anuncio(nome, f"MLB{nome}3", "dg010.sp", flex=True)


async def test_exemplo_e_a_prova_contra_o_que_o_robo_grava(c, db):
    """As 10 contas .sp têm a decisão que o próprio robô grava, anúncio por anúncio; as 4 de mala,
    fora hoje, entram no cálculo."""
    await _exemplo(c)
    await db.commit()
    for _ in range(2):  # a 2ª rodada já decide com o estado lido na 1ª
        assert (await flex_motor.rodar_motor())["rodou"]
    contas = await c.calcular()

    sp = [x for x in contas.values() if x.tag == ".sp"]
    assert len(sp) == 10 and all(x.motivo is None and x.movida_hoje for x in sp)
    gravado = {
        (e.integration_id, e.external_id): (
            e.desejado, e.motivo, e.saldo_sp, e.familias, e.observado
        )
        for e in (await db.execute(select(FlexAnuncioEstado))).scalars()
    }  # fmt: skip
    pela_tag = {
        a.anuncio.chave: (
            a.decisao.desejado,
            a.decisao.motivo,
            a.decisao.saldo,
            ",".join(a.decisao.familias) or None,
            a.anuncio.observado,
        )
        for x in sp
        for a in x.anuncios
    }
    assert len(pela_tag) == 2 * 9 + 8 * 3
    assert pela_tag == {k: gravado[k] for k in pela_tag}
    assert {v[0] for v in pela_tag.values()} == {"ligado", "desligado", "inelegivel"}

    cd = contas["poofy"]
    assert (cd.motivo, cd.movida_hoje, cd.cidade, cd.sem_leitura) == (None, False, "Saltinho", 3)
    d = await c.decisao("poofy", "MLBpoofy1")
    assert (d.desejado, d.saldo, d.skus_sp) == ("ligado", 84, ("b025.12",))
    assert (await c.decisao("poofy", "MLBpoofy2")).saldo == 112
    assert (await c.decisao("poofy", "MLBpoofy3")).desejado == "inelegivel"  # dg010.cd não existe


async def test_conta_em_pi_usa_o_saldo_do_pi(c):
    await c.produto("dg010.sp", 16)
    await c.produto("dg010.pi", 24)
    await c.conta("atlas", ".sp")
    await c.conta("pira", ".pi", origem="Piracicaba")
    await c.conta("lojapi", ".pi", "shopee")
    for conta in ("atlas", "pira", "lojapi"):
        await c.anuncio(conta, "1", "dg010.sp")
    saldos = {n: x.anuncios[0].decisao.saldo for n, x in (await c.calcular()).items()}
    assert saldos == {"atlas": 16, "pira": 24, "lojapi": 24}


async def test_quem_entra_e_por_que_nao(c, db):
    await c.conta("certa", ".sp")
    await c.conta("sem acento", ".sp", origem="SAO  BERNARDO DO CAMPO - SP")
    await c.conta("so o nome", ".sp", fk=False)
    db.add(  # a de mesmo nome, já arquivada, não conta
        Integration(
            user_id=c.dono,
            platform=IntegrationPlatform.ML,
            name="so o nome",
            credentials=encrypt_json({}),
            archived_at=datetime.now(UTC),
        )
    )
    await c.conta("sem tag", None)
    await c.conta("sem integracao", ".sp", integracao=False)
    await c.conta("dupla1", ".sp")
    await c.conta("dupla2", ".pi", integracao="dupla1")
    await c.conta("par1", ".sp")
    await c.conta("par2", ".sp", integracao="par1")
    await c.conta("meia1", ".sp")
    await c.conta("meia2", None, integracao="meia1")
    await c.conta("sem flex", ".sp", ativo=False)
    await c.conta("sem cidade", ".ra")
    await c.conta("nao lida", ".sp", origem=None)
    await c.conta("saltinho", ".sp", origem="Saltinho")
    await c.conta("arquivada", ".sp", archived_at=datetime.now(UTC))
    await c.conta("loja", ".ra", "shopee")  # Shopee: a Cidade não importa
    await c.conta("loja desligada", ".sp", "shopee", ativo=False)
    await c.conta("amazon", ".sp", "amazon", integracao=False)
    await c.conta("fora da lista", ".sp")
    await c.conta("velha", ".sp")
    await db.execute(
        update(FlexConta)
        .where(FlexConta.integration_id == c.iid["velha"])
        .values(origem_lida_em=datetime.now(UTC) - timedelta(hours=7))
    )
    contas = get_settings().flex_contas.split(",")
    contas.remove(str(c.iid["fora da lista"]))
    c.mp.setattr(get_settings(), "flex_contas", ",".join(contas))

    r = await c.calcular()
    assert {n: x.motivo for n, x in r.items()} == {
        "certa": None,
        "sem acento": None,
        "so o nome": None,
        "par1": None,
        "par2": None,
        "loja": None,
        "sem tag": "Sem tag: não mexe",
        "meia2": "Sem tag: não mexe",
        "fora da lista": "Fora da lista de contas do Flex",
        "sem integracao": "Sem integração",
        "dupla1": "Duas contas na mesma integração",
        "dupla2": "Duas contas na mesma integração",
        "meia1": "Duas contas na mesma integração",
        "sem flex": "Flex não contratado",
        "loja desligada": "Entrega Direta desligada",
        "sem cidade": "Tag sem Cidade",
        "nao lida": "Cidade de saída não lida",
        "velha": "Cidade de saída não lida",
        "saltinho": f"Sai de Saltinho; a tag é de {SBC}",
    }
    assert [x.plataforma for x in r.values()] == sorted(x.plataforma for x in r.values())


async def test_cd_mala_sem_tag_kits_e_o_que_nao_tem_produto(c):
    """Item 7, no banco: a Categoria, o kit pela composição e o estoque de `products`."""
    for sku, stock, categoria in [
        ("b025.12", 84, "Mala"), ("b002.12", 5, "Mala"), ("b002.18", 4, "Mala"),
        ("u001.110", 9, "Eletro"), ("u002.220", 3, "Eletro Usado"), ("b030.cd", 6, "Mala"),
        ("b030.sp", 6, "Mala"),
        ("a050", 9, "Celular"), ("z2827.us", 9, "Mala"), ("b099", 9, None),
        ("a019.cd", 8, "Celular"), ("dg010.sp", 9, "Celular"), ("b025.12+b002.12", 5, "Mala Kit"),
        ("b025.12+b030.sp", 6, "Mala Kit"),
    ]:  # fmt: skip
        await c.produto(sku, stock, categoria)
    await c.produto("b088", 9, "Mala", situacao="I")
    await c.produto("b002.12.18", 4, "Mala Kit", formato="E", de=("b002.12", "b002.18"))
    await c.produto("b003.12.18", 4, "Mala Kit", formato="E", de=("b002.12", "b030.cd"))
    await c.produto("b004.12.18", 4, "Mala Kit", formato="E", de=("b002.12", "b030.sp"))
    await c.produto("b005.12.18", 4, "Mala Kit", formato="E")  # composição desconhecida
    await c.conta("poofy", ".cd", origem="Saltinho")
    await c.conta("divino", ".dv", origem="Diadema")
    for sku in c.produtos:
        await c.anuncio("poofy", sku, sku)
        await c.anuncio("divino", sku, sku)
    r = await c.calcular()
    ligaria = {
        n: {
            a.anuncio.external_id: a.decisao.saldo
            for a in x.anuncios
            if a.decisao.desejado == "ligado"
        }
        for n, x in r.items()
    }
    assert ligaria["poofy"] == {
        "b025.12": 84, "b002.12": 5, "b002.18": 4, "u001.110": 9, "u002.220": 3,
        "b030.cd": 6, "b030.sp": 6,
        "a019.cd": 8, "b025.12+b002.12": 5, "b002.12.18": 4, "b003.12.18": 4,
    }  # fmt: skip
    assert ligaria["divino"] == {}  # nenhum produto .dv: nunca liga

    # Kits fora do Flex: os dois jeitos de escrever saem.
    c.mp.setattr(get_settings(), "flex_kits", False)
    fora = {
        a.anuncio.external_id
        for a in (await c.calcular())["poofy"].anuncios
        if a.decisao.desejado != "ligado"
    }
    assert {"b025.12+b002.12", "b002.12.18", "b003.12.18"} <= fora and "b025.12" not in fora

    await c.produto("dg010.dv", 7)
    assert (await c.decisao("divino", "dg010.sp")).saldo == 7


async def test_conta_que_o_robo_nao_move_hoje(c, db):
    """Item 9: só vale o que a rodada leu; o ligado conta como ligado pelo robô (1 ou 2 seguram)."""
    await c.produto("b001", 2, "Mala")
    await c.produto("b002", 9, "Mala")
    await c.produto("b003", 0, "Mala")
    await c.conta("poofy", ".cd", origem="Saltinho")
    for sku in ("b001", "b002", "b003"):
        await c.anuncio("poofy", sku, sku)
        # O que a tela sabe da conta não entra.
        db.add(
            FlexAnuncioEstado(
                integration_id=c.iid["poofy"],
                external_id=sku,
                plataforma="ml",
                desejado="inelegivel",
                observado="desligado",
                recusa="403 item down" if sku == "b001" else None,  # velha: ele está ligado
                aguardando_aprovacao=False,
                tentativas=0,
                leitura_falhas=0,
            )
        )
    poofy = (await c.calcular())["poofy"]
    assert (poofy.ligaria, poofy.desligaria, poofy.sem_leitura) == (0, 0, 3)

    agora = datetime.now(UTC)
    for sku, visto in {"b001": "ligado", "b002": "desligado", "b003": "ligado"}.items():
        db.add(
            FlexTagLeitura(
                integration_id=c.iid["poofy"], external_id=sku, observado=visto, reler_em=agora
            )
        )
    poofy = (await c.calcular())["poofy"]
    assert (poofy.ligaria, poofy.desligaria, poofy.sem_leitura) == (1, 1, 0)
    assert {a.anuncio.external_id: a.acao for a in poofy.anuncios} == {
        "b001": None,
        "b002": "ligar",
        "b003": "desligar",
    }
    # M-707 item 6: a marca "desligado à mão" não segura mais — a regra religa.
    await db.execute(update(FlexAnuncioEstado).values(desligado_mao_em=agora))
    assert (await c.calcular())["poofy"].ligaria == 1


async def test_shopee_so_leitura_nao_conta_nada(c, db):
    await c.produto("dg010.sp", 9)
    await c.conta("loja", ".sp", "shopee")
    await c.anuncio("loja", "100", "dg010.sp", flex=False)
    await db.commit()
    await flex_motor.rodar_motor()
    assert (await c.calcular())["loja"].ligaria == 1
    c.mp.setattr(get_settings(), "flex_shopee_escrita", False)
    assert (await c.calcular())["loja"].ligaria == 0


# ---- A rodada de observar ----------------------------------------------------------------------


async def _foto(db) -> dict[str, str]:
    """Uma assinatura do conteúdo de cada tabela."""
    await db.rollback()
    out = {}
    for t in Base.metadata.sorted_tables:
        q = f"SELECT md5(string_agg(x::text, '' ORDER BY x::text)) FROM \"{t.schema}\".{t.name} x"  # noqa: S608
        out[t.name] = (await db.execute(text(q))).scalar()
    return out


async def test_observar_so_muda_as_duas_tabelas_proprias(c, db):
    await _exemplo(c)
    await db.commit()
    await flex_motor.rodar_motor()
    antes, escritas = await _foto(db), (c.ml.escritas[:], c.shopee.escritas[:])
    c.ml.chamadas.clear()
    c.shopee.chamadas.clear()

    await worker.flex_tag_conta_tick({})
    depois = await _foto(db)
    assert {t for t in antes if antes[t] != depois[t]} == {"flex_tag_conta", "flex_tag_leitura"}
    assert (c.ml.escritas, c.shopee.chamadas) == ([], [])
    assert escritas == ([], [])
    # Só as 4 contas que o robô não move hoje são lidas, uma vez cada anúncio.
    assert sorted(c.ml.leituras) == sorted(
        f"MLB{n}{i}" for n in ("poofy", "m1", "m2", "m3") for i in (1, 2, 3)
    )

    contas = await c.calcular()
    linhas = {x.store_info_id: x for x in (await db.execute(select(FlexTagConta))).scalars()}
    assert len(linhas) == len(contas) == 14
    poofy = linhas[contas["poofy"].store_id]
    assert (poofy.tag, poofy.motivo, poofy.sem_leitura) == (".cd", None, 3)
    assert poofy.calculado_em > datetime.now(UTC) - timedelta(minutes=1)
    atlas = linhas[contas["atlas"].store_id]
    esperado = contas["atlas"]
    assert (atlas.ligaria, atlas.desligaria) == (esperado.ligaria, esperado.desligaria)
    assert atlas.ligaria and atlas.desligaria

    # Na hora seguinte, o que foi lido já conta, e nada é lido de novo. b025.12 já ligado: fica.
    await db.rollback()
    c.ml.chamadas.clear()
    await worker.flex_tag_conta_tick({})
    assert c.ml.chamadas == []
    poofy = await db.get(FlexTagConta, contas["poofy"].store_id)
    assert (poofy.ligaria, poofy.desligaria, poofy.sem_leitura) == (1, 1, 0)


async def test_o_robo_de_hoje_e_o_mesmo_com_a_chave_em_qualquer_valor(c, db):
    await _exemplo(c)
    await db.commit()
    fotos = []
    for valor in ("desligado", "observar", "ativo"):
        c.mp.setattr(get_settings(), "flex_tag_por_conta", valor)
        await flex_motor.rodar_motor()
        linhas = (await db.execute(select(FlexAnuncioEstado))).scalars().all()
        fotos.append(
            {
                (e.integration_id, e.external_id): (e.desejado, e.motivo, e.saldo_sp, e.familias)
                for e in linhas
            }
        )
        await db.execute(delete(FlexAnuncioEstado))
        await db.commit()
        await worker.flex_tag_conta_tick({})
    assert fotos[0] and fotos[0] == fotos[1] == fotos[2]


async def test_ate_400_leituras_primeiro_as_que_nunca_foram_lidas(c, db):
    await c.produto("b001", 9, "Mala")
    await c.conta("poofy", ".cd", origem="Saltinho")
    agora = datetime.now(UTC)
    for i in range(6):
        await c.anuncio("poofy", f"MLB{i}", "b001", flex=True)
    for ext, dias in {"MLB0": -2, "MLB1": -6, "MLB2": 2}.items():
        db.add(
            FlexTagLeitura(
                integration_id=c.iid["poofy"],
                external_id=ext,
                observado="desligado",
                reler_em=agora + timedelta(days=dias),
            )
        )
    await db.commit()
    assert flex_motor._TETO_LEITURAS_ML == 400
    c.mp.setattr(flex_motor, "_TETO_LEITURAS_ML", 4)
    del c.ml.estado["MLB3"]  # a leitura falha (404)
    del c.ml.estado["MLB1"]
    await flex_tag_conta.observar()
    assert c.ml.leituras == ["MLB3", "MLB4", "MLB5", "MLB1"]  # depois, a mais velha
    lido = {
        x.external_id: (x.observado, x.reler_em > agora)
        for x in (await db.execute(select(FlexTagLeitura))).scalars()
    }
    assert lido == {
        "MLB0": ("desligado", False),
        "MLB1": ("desligado", True),  # falhou: fica a leitura anterior
        "MLB2": ("desligado", True),
        "MLB3": (None, True),
        "MLB4": ("ligado", True),
        "MLB5": ("ligado", True),
    }


@pytest.mark.parametrize(("dura", "lidos"), [(0.2, 5), (60, 2)])
async def test_espera_a_rodada_do_robo_e_para_no_prazo(c, db, dura, lidos):
    """A trava também é a do pedido Flex novo, de segundos: as leituras esperam e seguem."""
    await c.produto("b001", 9, "Mala")
    await c.conta("poofy", ".cd", origem="Saltinho")
    for i in range(5):
        await c.anuncio("poofy", f"MLB{i}", "b001", flex=True)
    await db.commit()
    c.mp.setattr(flex_tag_conta, "_ESPERA_ROBO_S", 0.05)
    c.mp.setattr(flex_tag_conta, "_PRAZO_LEITURAS_S", 2)
    ler, rodada = c.ml.ler_flex, []

    async def termina():
        await asyncio.sleep(dura)
        await db.rollback()

    async def com_a_rodada(item):
        if len(c.ml.leituras) == 1:
            assert await flex_motor._travar(db, flex_motor._MOTOR_LOCK_KEY)
            rodada.append(asyncio.create_task(termina()))
        return await ler(item)

    c.ml.ler_flex = com_a_rodada
    await flex_tag_conta.observar()
    assert len(c.ml.leituras) == lidos
    rodada[0].cancel()
    await db.rollback()
    assert len((await db.execute(select(FlexTagLeitura))).scalars().all()) == lidos
    assert len((await db.execute(select(FlexTagConta))).scalars().all()) == 1


async def test_a_leitura_nao_segura_a_trava_do_anuncio(c, db):
    """Senão a emergência ("Desligar tudo") daria o anúncio por ocupado e o deixaria ligado."""
    await c.produto("b001", 9, "Mala")
    await c.conta("poofy", ".cd", origem="Saltinho")
    await c.anuncio("poofy", "MLB0", "b001", flex=True)
    await db.commit()
    ler, livre = c.ml.ler_flex, []

    async def ler_flex(item):
        livre.append(await flex_motor._travar(db, flex_motor._chave_trava(c.iid["poofy"], item)))
        return await ler(item)

    c.ml.ler_flex = ler_flex
    await flex_tag_conta.observar()
    assert livre == [True]


async def test_leitura_que_falhou_volta_em_horas(c):
    await c.produto("b001", 9, "Mala")
    await c.conta("poofy", ".cd", origem="Saltinho")
    for i in range(2):
        await c.anuncio("poofy", f"MLB{i}", "b001", flex=True)
    contas = (await c.calcular()).values()
    ler, caiu = c.ml.ler_flex, {"MLB0"}

    async def ler_flex(item):
        r = await ler(item)
        return ResultadoFlex(REPETIR, status_http=500) if item in caiu else r

    c.ml.ler_flex = ler_flex

    async def lidos(horas):
        c.ml.chamadas.clear()
        await flex_tag_conta._ler_o_que_falta(contas, datetime.now(UTC) + timedelta(hours=horas))
        return c.ml.leituras

    assert await lidos(0) == ["MLB0", "MLB1"]
    assert await lidos(1) == []
    caiu.clear()
    assert await lidos(7) == ["MLB0"]
    caiu.add("MLB1")  # a releitura, 3 dias depois, também pode cair
    assert await lidos(73) == ["MLB1"]
    assert await lidos(80) == ["MLB0", "MLB1"]


async def test_conta_sem_cliente_nao_gasta_as_vagas_das_outras(c, db):
    await c.produto("b001", 9, "Mala")
    for nome in ("poofy", "quebrada"):
        await c.conta(nome, ".cd", origem="Saltinho")
        for i in range(210):
            await c.anuncio(nome, f"MLB{nome}{i}", "b001", flex=True)
    await db.commit()
    cliente = flex_motor.montar_cliente

    async def montar(integ):
        if integ.name == "quebrada":
            raise RuntimeError("token recusado")
        return await cliente(integ)

    c.mp.setattr(flex_motor, "montar_cliente", montar)
    await flex_tag_conta.observar()
    assert len(c.ml.leituras) == 210


async def test_flex_desligado_ou_todas_sem_tag_nao_roda(c, db):
    await c.conta("atlas", None)
    await db.commit()
    await flex_tag_conta.observar()
    await c.conta("fiore", ".sp")
    await db.commit()
    c.mp.setattr(get_settings(), "flex_modo", "desligado")
    await flex_tag_conta.observar()
    assert (await db.execute(select(FlexTagConta))).scalars().all() == []


@pytest.mark.parametrize(
    "tabela", ["store_info_flex", "produto_tag_cidades", "flex_tag_conta", "flex_tag_leitura"]
)
async def test_sem_uma_das_tabelas_nao_roda_e_nao_da_erro(c, db, tabela):
    await c.produto("b001", 9, "Mala")
    await c.conta("poofy", ".cd", origem="Saltinho")
    await c.anuncio("poofy", "MLB1", "b001", flex=True)
    await db.commit()
    schema = Base.metadata.schema
    await db.execute(text(f'ALTER TABLE "{schema}".{tabela} RENAME TO {tabela}_fora'))
    await db.commit()
    try:
        with structlog.testing.capture_logs() as logs:
            await worker.flex_tag_conta_tick({})
        poofy = (await c.calcular())["poofy"]
    finally:
        await db.rollback()
        await db.execute(text(f'ALTER TABLE "{schema}".{tabela}_fora RENAME TO {tabela}'))
        await db.commit()
    assert logs == [] and c.ml.chamadas == []
    assert (await db.execute(select(FlexTagConta))).scalars().all() == []
    assert poofy.motivo == {
        "store_info_flex": "Sem tag: não mexe",
        "produto_tag_cidades": "Tag sem Cidade",
    }.get(tabela)


async def test_erro_vira_so_log(monkeypatch):
    async def estoura():
        raise RuntimeError("banco fora")

    monkeypatch.setattr(get_settings(), "flex_tag_por_conta", "observar")
    monkeypatch.setattr(flex_tag_conta, "observar", estoura)
    await worker.flex_tag_conta_tick({})
