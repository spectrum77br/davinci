"""M-882 (14/12/2026) — Atendimento › Caixa: a ficha do pedido, a da tela Pedidos.

GET /api/atendimento/conversas/{id}/ficha (`services/atendimento/ficha_pedido.py`). O ERP é o de
verdade (erp_local.api.create_app numa base SQLite temporária), ligado por httpx.ASGITransport no
lugar da rede interna e atrás do portão, como na produção (o molde: tests/test_pedidos_consulta.py).
Nada sai daqui: nem loja, nem o sistema de pedidos. Os compradores são inventados.

O que estes testes seguram:
  - quem tem Pedidos recebe a ficha inteira; quem não tem, o CPF, a rua, o número, o complemento, o
    telefone e o fim do CEP já mascarados NO SERVIDOR (o dado não aparece no corpo da resposta);
  - o vazio continua vazio (null), sem máscara que finja um dado;
  - os botões: a equipe de venda só dentro da cerca; a cópia e quem só lê, nenhum;
  - o ML de carrinho acha a venda pelo pack; o não pago diz que espera pagamento; o ERP fora, 200;
  - o pedido 261211JGHN7BQP: as alterações que o ERP já traz não são aplicadas de novo.
"""

from __future__ import annotations

import base64
import importlib.util
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text

from app.config import get_settings
from app.erp_local import pii, store_sales_filtros
from app.erp_local.api import create_app
from app.models import (
    AtendimentoCanal,
    AtendimentoPedidoComprador,
    BlingKitComponent,
    BlingOrder,
    ConciliacaoPedido,
    Integration,
    IntegrationPlatform,
    Product,
    StoreInfo,
    UserRole,
)
from app.models.pedido_situacao import PedidoAlteracao
from app.security.cipher import encrypt_json
from app.services import erp_acesso, pedido_alteracoes, pedidos_consulta
from app.services.atendimento import ficha_pedido, gravar
from tests.lojas_da_pessoa import dar_lojas

AGORA = datetime.now(UTC)
SHOPEE, N_SHOPEE = "261130KQCTTCRB", "311299"
ML_ORDER, ML_PACK, N_ML = "2000016301250687", "2000007000000001", "310854"
TEMU, N_TEMU = "PO-029-00000000000000001", "303455"
VER = {"erp_pedidos": {"view": True, "edit": False, "delete": False}}
CPF, RUA, TELEFONE, CEP = "12345678909", "Rua Augusta", "11999990000", "01310100"
PODE = ("pode_alterar", "pode_incluir", "pode_tirar", "pode_tirar_o_unico", "pode_alterar_cliente")

_spec = importlib.util.spec_from_file_location(
    "exemplo_da_ficha_do_erp",
    Path(__file__).resolve().parents[1] / "erp_local_tests" / "test_store_sales_lista.py",
)
e = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(e)


class Rede(httpx.AsyncBaseTransport):
    """A rede interna até o ERP do teste: conta as leituras e pode cair."""

    def __init__(self, app):
        self._dentro = httpx.ASGITransport(app=app)
        self.pedidos: list[tuple[str, str]] = []
        self.cabecalhos: list[dict[str, str]] = []
        self.fora = False

    async def handle_async_request(self, request):
        self.pedidos.append((request.method, request.url.path))
        self.cabecalhos.append(dict(request.headers))
        if self.fora:
            raise httpx.ConnectError("ERP fora")
        return await self._dentro.handle_async_request(request)


@pytest.fixture(autouse=True)
def _limpo(monkeypatch):
    s = get_settings()
    for nome in ("atendimento_leitura_ativa", "atendimento_envio_ativo", "atendimento_ia_ativa"):
        monkeypatch.setattr(s, nome, False)
    monkeypatch.setattr(s, "atendimento_usuarios", "")

    # O saldo ao vivo do "estoque N": nunca sai do teste.
    async def _sem_rede(session, p):
        return {i["sku"]: {"disponivel": 7, "falta": False} for i in p.itens}

    monkeypatch.setattr(pedido_alteracoes, "_estoque_para_a_tela", _sem_rede)
    monkeypatch.setattr(pedido_alteracoes, "tirar_o_unico_liberado", lambda: True)
    ficha_pedido._MEMORIA.clear()
    store_sales_filtros.forget()
    yield
    ficha_pedido._MEMORIA.clear()
    store_sales_filtros.forget()


@pytest.fixture(autouse=True)
async def _limpa_kits(db):
    yield
    await db.execute(text("DELETE FROM bling_kit_components"))
    await db.commit()


@pytest.fixture
def erp(tmp_path, monkeypatch):
    """O ERP com uma venda da Shopee (kit), uma do ML de carrinho e uma da cópia (Temu)."""
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv(pii.KEY_ENV, base64.urlsafe_b64encode(bytes(range(32))).decode())
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    e.catalog(base)
    e.account(base, "shopee", e.VORTAN, "vortan")
    e.account(base, "ml", e.MARQUEZINI, "marquezini")
    e.reference(base, "teams", [{"id": e.VORTAN, "team": "2"}, {"id": e.MARQUEZINI, "team": "1"}])
    e.reference(base, "stores", [
        {"id": "s1", "bling_store_id": "205925390", "integration_id": e.VORTAN, "name": "Temu X"},
    ])
    e.reference(base, "orders", [{
        "id": "t1", "number": N_TEMU, "store_number": TEMU, "situation": "15",
        "store": "205925390", "date": "2026-11-09T03:00:00+00:00", "total": "47.93",
        "items": [{"sku": "a001.pi", "quantity": 2, "unit_price": "18.965"}],
    }])
    e.sale(
        base, "shopee", e.VORTAN, SHOPEE, "READY_TO_SHIP", [("dg090.pi+a001.pi", 1)],
        fulfilled_by="MERCHANT",
    )
    e.mirror(base, SHOPEE, N_SHOPEE, "6", [("dg090.pi+a001.pi", "1")])
    e.buyer(base, "shopee", e.VORTAN, SHOPEE, "Comprador Inventado", CEP)
    e.sale(
        base, "ml", e.MARQUEZINI, ML_ORDER, "paid", [("b112.16.20.24", 1)], pack=ML_PACK,
        created="2026-11-27T13:00:00+00:00",
    )
    e.mirror(base, ML_PACK, N_ML, "9", [("b112.16.20.24", "1")])
    rede = Rede(app)
    monkeypatch.setattr(pedidos_consulta, "_TRANSPORTE_ERP", rede)
    base.rede = rede
    return base


class Caixa:
    """As conversas do cenário, com o espelho dos pedidos delas."""

    def __init__(self, db, dono):
        self.db, self.dono, self.lojas = db, dono, {}

    async def loja(self, plataforma: IntegrationPlatform):
        if plataforma not in self.lojas:
            i = Integration(
                user_id=self.dono.id, platform=plataforma, name=f"loja {plataforma.value}",
                credentials=encrypt_json({"access_token": "t"}),
            )
            self.db.add(i)
            await self.db.flush()
            c = AtendimentoCanal(
                integration_id=i.id, plataforma=plataforma.value, canal="chat", modo="observar",
                status="ok",
            )
            self.db.add(c)
            await self.db.commit()
            self.lojas[plataforma] = (i, c)
        return self.lojas[plataforma]

    async def conversa(self, plataforma, pedido, *, dados=None):
        i, c = await self.loja(plataforma)
        conversa, _ = await gravar.upsert_conversa(
            self.db, canal=c, integration=i, plataforma=c.plataforma, canal_nome=c.canal,
            externo_id=f"conv-{uuid4().hex[:8]}", pedido_marketplace=pedido,
            comprador_nome="Comprador", dados=dados,
        )
        await self.db.commit()
        return conversa

    async def espelho(self, numero, numeroloja, itens, *, situacao="6", loja=None, bling_id=9001):
        for k, (sku, qtd) in enumerate(itens):
            self.db.add(BlingOrder(
                bling_id=bling_id, item_index=k, numero=numero, numeroloja=numeroloja,
                situacao=situacao, loja=loja, item_codigo=sku, item_descricao=f"Produto {sku}",
                item_quantidade=qtd, data=AGORA,
            ))
        await self.db.commit()


@pytest.fixture
async def dono(make_user):
    return await make_user(role=UserRole.ADMIN, email=f"adm-{uuid4().hex[:6]}@davinci-test.com")


@pytest.fixture
def caixa(db, dono):
    return Caixa(db, dono)


@pytest.fixture
def liberado(dono, auth_as, monkeypatch):
    """Quem tem Pedidos inteiro (o DaVinci ERP)."""
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({dono.email}))
    auth_as(dono)
    return dono


async def ler(client, conversa, **params) -> dict:
    r = await client.get(f"/api/atendimento/conversas/{conversa.id}/ficha", params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def alteracao(db, numero, tipo, *, minutos=0, valor=None, quantidade=1, recebe=None, **skus):
    db.add(PedidoAlteracao(
        numero=numero, bling_id=9001, quando=AGORA + timedelta(minutes=minutos),
        usuario_nome="israel", tipo=tipo, texto=f"{tipo} {minutos}",
        dados={"quantidade": quantidade, "valor": valor, "sku_recebe": recebe}, **skus,
    ))
    await db.commit()


# ── A ficha inteira ───────────────────────────────────────────────────────


async def test_quem_tem_pedidos_recebe_a_ficha_da_tela_pedidos(db, client, erp, caixa, liberado):
    c = await caixa.conversa(IntegrationPlatform.SHOPEE, SHOPEE)
    await caixa.espelho(N_SHOPEE, SHOPEE, [("dg090.pi+a001.pi", 1)], situacao="21")
    integ, _ = await caixa.loja(IntegrationPlatform.SHOPEE)
    db.add(ConciliacaoPedido(
        integration_id=integ.id, platform=IntegrationPlatform.SHOPEE, pedido_bling=N_SHOPEE,
        venda_frete=Decimal("12.34"),
    ))
    await db.commit()
    f = await ler(client, c)
    assert f["estado"] == "ficha" and f["numero"] == N_SHOPEE and f["numero_loja"] == SHOPEE
    assert f["cliente"] == {
        "nome": "Comprador Inventado", "documento": CPF, "conta": "vortan",
        "situacao_na_conta": "READY_TO_SHIP",
    }
    assert f["endereco"] == {
        "nome": "Comprador Inventado", "cep": CEP, "uf": "SP", "cidade": "São Paulo",
        "bairro": "Consolação", "endereco": RUA, "numero": "100", "complemento": "apto 4",
        "telefone": TELEFONE,
    }
    assert f["transportador"] == {"logistica": "Envio pelo vendedor", "servico": "Logística Shopee"}
    assert f["detalhes"]["numero_pedido"] == SHOPEE and f["detalhes"]["origem"] == "Shopee"
    assert f["detalhes"]["data_venda"] == "29/11/2026"
    assert f["detalhes"]["numero_loja_virtual"] == SHOPEE
    (produto,) = f["produtos"]
    assert produto["sku"] == "dg090.pi+a001.pi" and produto["quantidade"] == 1
    assert [(p["sku"], p["quantidade"]) for p in produto["componentes"]] == [
        ("dg090.pi", 1), ("a001.pi", 1),
    ]
    t = f["totais"]
    assert t["itens"] == 1 and t["quantidades"] == 1 and t["total"] == 3095
    assert t["ve_frete_plataforma"] is True and t["frete_plataforma"] == 12.34
    assert f["adicionais"]["falta"] == "Nada" and f["adicionais"]["corrigido"] == []
    assert f["adicionais"]["guardado_em"]
    assert all(f[p] is True for p in ("pode_alterar", "pode_incluir", "pode_alterar_cliente"))
    assert f["motivo"] is None and f["alteracoes"] == []
    assert f["estoque"] == {"dg090.pi+a001.pi": {"disponivel": 7, "falta": False}}
    # Sem margem e sem brinde: nem o nome dos campos sai.
    corpo = json.dumps(f, ensure_ascii=False).lower()
    assert "margem" not in corpo and "brinde" not in corpo and "bling" not in corpo


async def test_sem_pedidos_o_dado_do_cliente_sai_mascarado_do_servidor(
    db, client, erp, caixa, make_user, auth_as
):
    """O CPF, a rua, o número, o complemento, o telefone e o fim do CEP não estão no corpo."""
    c = await caixa.conversa(IntegrationPlatform.SHOPEE, SHOPEE)
    await caixa.espelho(N_SHOPEE, SHOPEE, [("dg090.pi+a001.pi", 1)])
    integ, _ = await caixa.loja(IntegrationPlatform.SHOPEE)
    leitora = await make_user(role=UserRole.USER, email=f"u-{uuid4().hex[:6]}@davinci-test.com")
    await dar_lojas(db, leitora, integ)
    # O administrador fora da lista do ERP é a mesma coisa: quem manda é `liberado`.
    for quem in (leitora, caixa.dono):
        auth_as(quem)
        r = await client.get(f"/api/atendimento/conversas/{c.id}/ficha")
        assert r.status_code == 200, r.text
        for real in (CPF, RUA, TELEFONE, CEP, "apto 4"):
            assert real not in r.text, real
        f = r.json()
        assert f["cliente"]["documento"] == "•••.•••.•••-••"
        assert f["endereco"] == {
            "nome": "Comprador Inventado", "cep": "01310-•••", "uf": "SP", "cidade": "São Paulo",
            "bairro": "Consolação", "endereco": "•••", "numero": "•••", "complemento": "•••",
            "telefone": "•••",
        }
        assert not any(f[p] for p in PODE)
        assert f["motivo"] is None and f["estoque"] is None and f["incluidos"] == []
        # Os totais são de todos; o Frete da plataforma, só de quem tem Pedidos.
        assert f["totais"]["total"] == 3095
        assert f["totais"]["ve_frete_plataforma"] is False
        assert f["totais"]["frete_plataforma"] is None


async def test_onde_nao_ha_dado_nao_ha_mascara(db, client, erp, caixa, auth_as):
    """O ML de carrinho sem comprador guardado: vazio é null, nunca "•••"."""
    c = await caixa.conversa(IntegrationPlatform.ML, ML_ORDER, dados={"pack_id": ML_PACK})
    await caixa.espelho(N_ML, ML_PACK, [("b112.16.20.24", 1)], situacao="9")
    auth_as(caixa.dono)
    f = await ler(client, c)
    assert f["estado"] == "ficha" and f["cliente"]["documento"] is None
    assert set(f["endereco"].values()) == {None}
    assert "•" not in json.dumps(f, ensure_ascii=False)
    assert f["adicionais"] == {
        "guardado_em": None, "falta": "comprador não guardado", "corrigido": [],
    }


async def test_o_carrinho_do_ml_acha_a_venda_pelo_pack(db, client, erp, caixa, liberado):
    """A conversa tem o número do pedido; o sistema e o ERP guardam a venda pelo pack."""
    c = await caixa.conversa(IntegrationPlatform.ML, ML_ORDER, dados={"pack_id": ML_PACK})
    await caixa.espelho(N_ML, ML_PACK, [("b112.16.20.24", 1)], situacao="9")
    f = await ler(client, c)
    assert f["estado"] == "ficha" and f["numero"] == N_ML and f["numero_loja"] == ML_PACK
    assert f["detalhes"]["numero_loja_virtual"] == ML_ORDER
    assert f["transportador"]["servico"].startswith("Logística ")
    assert len(f["produtos"][0]["componentes"]) == 3


async def test_a_copia_nao_tem_cliente_nem_botao(db, client, erp, caixa, liberado):
    """A conta que o ERP não lê (Temu da cópia): sem a ficha da venda, nada a mudar."""
    c = await caixa.conversa(IntegrationPlatform.TEMU, TEMU)
    await caixa.espelho(N_TEMU, TEMU, [("a001.pi", 2)], situacao="15")
    await alteracao(db, N_TEMU, "produto_incluido", valor=0.01, sku_depois="dg090.pi")
    f = await ler(client, c)
    assert f["estado"] == "ficha" and f["numero"] == N_TEMU
    assert f["cliente"] is None and f["endereco"] is None and f["adicionais"] is None
    assert f["transportador"] == {"logistica": None, "servico": "Logística Temu"}
    assert not any(f[p] for p in PODE) and f["motivo"] is None
    assert f["totais"]["total"] == 47.93 and len(f["alteracoes"]) == 1


# ── Os botões ─────────────────────────────────────────────────────────────


async def test_a_equipe_de_venda_altera_os_produtos_so_na_cerca_dela(
    db, client, erp, caixa, dono, make_user, auth_as
):
    """Londres (101) com tag de mala: a venda da loja dela, sim; a da loja de outra, só lê. Nunca
    altera o cliente, e o CPF vai mascarado."""
    db.add(StoreInfo(
        user_id=dono.id, platform="ml", account_name="marquezini", bling_store_id="8811",
        sales_team=101,
    ))
    dela = await caixa.conversa(IntegrationPlatform.ML, ML_PACK)
    await caixa.espelho(N_ML, ML_PACK, [("b112.16.20.24", 1)], loja="8811", bling_id=41)
    outra = await caixa.conversa(IntegrationPlatform.SHOPEE, SHOPEE)
    await caixa.espelho(N_SHOPEE, SHOPEE, [("dg090.pi+a001.pi", 1)], loja="9922", bling_id=42)
    londres = await make_user(
        role=UserRole.USER, permissions=VER, email=f"l-{uuid4().hex[:6]}@davinci-test.com"
    )
    londres.stock_tags, londres.sales_teams = ["mala"], [101]
    await db.commit()
    for p in (IntegrationPlatform.ML, IntegrationPlatform.SHOPEE):
        await dar_lojas(db, londres, (await caixa.loja(p))[0])
    auth_as(londres)
    f = await ler(client, dela)
    assert f["pode_alterar"] and f["pode_incluir"] and f["pode_tirar_o_unico"]
    assert f["pode_alterar_cliente"] is False and f["estoque"]
    f = await ler(client, outra)
    assert not any(f[p] for p in PODE) and f["cliente"]["documento"] == "•••.•••.•••-••"
    # Sem tag de estoque a cerca responde 403: aqui é só "não pode", a ficha abre.
    londres.permissions = {**VER, "controle_estoque_pedidos_todas_tags": False}
    londres.stock_tags = []
    await db.commit()
    f = await ler(client, dela)
    assert f["estado"] == "ficha" and not any(f[p] for p in PODE)


async def test_troca_em_andamento_diz_por_que_nao_altera(
    db, client, erp, caixa, liberado, monkeypatch
):
    async def _aberta(session, numero):
        return object()

    monkeypatch.setattr(pedido_alteracoes.troca, "troca_aberta_do_pedido", _aberta)
    c = await caixa.conversa(IntegrationPlatform.SHOPEE, SHOPEE)
    await caixa.espelho(N_SHOPEE, SHOPEE, [("dg090.pi+a001.pi", 1)])
    f = await ler(client, c)
    assert f["pode_alterar"] is False
    assert f["motivo"] == pedido_alteracoes.TEXTOS["troca_em_andamento"]


# ── Os produtos com as alterações ─────────────────────────────────────────


async def test_o_incluido_aparece_nos_produtos_nos_totais_e_nas_alteracoes(
    db, client, erp, caixa, dono, liberado
):
    """O ERP ainda não leu o incluído: a linha entra a 0,01, com as peças do cadastro de kits."""
    c = await caixa.conversa(IntegrationPlatform.SHOPEE, SHOPEE)
    await caixa.espelho(N_SHOPEE, SHOPEE, [("dg090.pi+a001.pi", 1)])
    db.add_all([
        Product(user_id=dono.id, sku="Kit.Novo", name="Kit novo", stock=3, bling_product_id=700),
        Product(user_id=dono.id, sku="peca.a", name="Peça A", stock=3, bling_product_id=701),
    ])
    db.add(BlingKitComponent(
        kit_bling_product_id=700, component_bling_product_id=701, quantidade=2
    ))
    await db.commit()
    antes = await ler(client, c)
    await alteracao(db, N_SHOPEE, "produto_incluido", valor=0.01, sku_depois="kit.novo")
    f = await ler(client, c)
    assert [p["sku"] for p in f["produtos"]] == ["dg090.pi+a001.pi", "kit.novo"]
    novo = f["produtos"][1]
    assert novo["nome"] == "Kit novo" and novo["valor_total"] == 0.01 and novo["quantidade"] == 1
    assert novo["componentes"] == [{"sku": "peca.a", "nome": "Peça A", "quantidade": 2}]
    assert f["totais"]["itens"] == 2 and f["totais"]["quantidades"] == 2
    # Soma aos Produtos e ao Desconto; o total da venda não muda.
    assert round(f["totais"]["produtos"] - antes["totais"]["produtos"], 2) == 0.01
    assert round(f["totais"]["desconto"] - (antes["totais"]["desconto"] or 0), 2) == 0.01
    assert f["totais"]["total"] == antes["totais"]["total"]
    (a,) = f["alteracoes"]
    assert a["usuario"] == "israel" and a["texto"] == "produto_incluido 0"
    assert set(a) == {"id", "data", "hora", "usuario", "texto"}


ROSA = {"sku": "b112.16.20.24", "nome": "Rosa", "quantidade": "1", "valor_total": "639.73"}
PRETO = {"sku": "b115.16.20.24", "nome": "Preto", "quantidade": "1", "valor_total": "639.73"}


def _inc(sku=PRETO["sku"]):
    return {"tipo": "produto_incluido", "sku_depois": sku, "nome_depois": "Preto",
            "quantidade": 1, "valor": 0.01}


def _tir(sku=PRETO["sku"], recebe=None, valor=0.01):
    return {"tipo": "produto_removido", "sku_antes": sku, "valor": valor, "sku_recebe": recebe}


TROCA = {"tipo": "produto_trocado", "sku_antes": ROSA["sku"], "sku_depois": PRETO["sku"],
         "nome_depois": "Preto", "quantidade": 1, "valor": 2700}


@pytest.mark.parametrize(
    ("lista", "alteracoes", "codigos", "total_dos_itens"),
    [
        # 1) O ERP já traz o pedido como ficou: só o Preto, o vendido de agora (antes: lista vazia).
        ([PRETO], [TROCA, _tir(), _inc(), _tir(), _inc()], [PRETO["sku"]], 639.73),
        # 2) O ERP ainda com o pedido de antes da troca: só a troca é aplicada por cima.
        ([ROSA], [TROCA, _tir(), _inc(), _tir(), _inc()], [PRETO["sku"]], 639.73),
        # 3) Parado no 2º incluir (o Rosa vendido e o Preto a 0,01): o Rosa vira o Preto.
        (
            [ROSA, {**PRETO, "valor_total": "0.01"}],
            [TROCA, _tir(), _inc(), _tir(), _inc()],
            [PRETO["sku"]],
            639.73,
        ),
        # 4) Só o incluir: soma 0,01 nos Produtos.
        ([ROSA], [_inc()], [ROSA["sku"], PRETO["sku"]], 639.74),
        # 5) Tirar um vendido: o valor passa para quem recebeu.
        ([ROSA, PRETO], [_tir(recebe=ROSA["sku"], valor=639.73)], [ROSA["sku"]], 639.73),
    ],
    ids=["ja_traz", "antes_da_troca", "no_meio", "so_o_incluir", "tirar_com_quem_recebe"],
)
async def test_261211jghn7bqp_so_aplica_o_que_o_erp_ainda_nao_traz(
    db, lista, alteracoes, codigos, total_dos_itens
):
    """Os casos de erp_local_tests/pedidos2.cjs (14/12, order 261211JGHN7BQP), no servidor."""
    itens = await ficha_pedido.produtos_com_alteracoes(db, lista, alteracoes)
    assert [i["sku"] for i in itens] == codigos
    t = ficha_pedido.totais_com_alteracoes(
        {"produtos": "639.73", "desconto": None, "total": "639.73"}, alteracoes
    )
    assert t["produtos"] == total_dos_itens and t["total"] == 639.73
    if alteracoes[0]["tipo"] == "produto_removido":
        assert itens[0]["valor_total"] == 1279.46


# ── Sem ficha: sempre 200, com o motivo e a frase ─────────────────────────


async def test_sem_pedido_nao_vai_ao_erp(client, erp, caixa, liberado):
    c = await caixa.conversa(IntegrationPlatform.ML, None)
    f = await ler(client, c)
    assert (f["estado"], f["motivo"], f["texto"]) == (
        "sem_ficha", "sem_pedido", "Conversa sem pedido.",
    )
    r = await client.get(f"/api/atendimento/conversas/ig:{uuid4()}/ficha")
    assert r.status_code == 200 and r.json()["motivo"] == "sem_pedido"
    assert erp.rede.pedidos == []


async def test_nao_pago_diz_que_espera_o_pagamento(db, client, erp, caixa, liberado):
    sn = "261214NAOPAGO"
    c = await caixa.conversa(IntegrationPlatform.SHOPEE, sn)
    integ, _ = await caixa.loja(IntegrationPlatform.SHOPEE)
    criado = datetime(2026, 12, 14, 12, 30, tzinfo=UTC)
    linha = AtendimentoPedidoComprador(
        integration_id=integ.id, plataforma="shopee", comprador_id="777", pedido=sn,
        status="UNPAID", total=2182.95, criado_em=criado, itens_resumo="1× Celular inventado",
    )
    db.add(linha)
    await db.commit()
    f = await ler(client, c)
    assert (f["motivo"], f["texto"]) == ("aguardando_pagamento", "Pedido aguardando pagamento.")
    assert f["status"] == "Aguardando pagamento" and f["total"] == 2182.95
    assert f["itens_resumo"] == "1× Celular inventado"
    assert datetime.fromisoformat(f["criado_em"]) == criado
    # Pago e ainda fora do espelho: só falta chegar.
    linha.status = "READY_TO_SHIP"
    await db.commit()
    f = await ler(client, c)
    assert (f["motivo"], f["texto"]) == ("fora_do_sistema", "Pedido ainda não chegou ao sistema.")
    assert f["total"] is None and erp.rede.pedidos == []


async def test_pedido_que_o_erp_nao_tem(client, erp, caixa, liberado):
    c = await caixa.conversa(IntegrationPlatform.SHOPEE, "SN-FORA")
    await caixa.espelho("399999", "SN-FORA", [("x", 1)])
    f = await ler(client, c)
    assert (f["motivo"], f["texto"]) == ("nao_encontrado", "Pedido não encontrado.")


async def test_erp_fora_responde_200_com_a_frase(client, erp, caixa, liberado):
    c = await caixa.conversa(IntegrationPlatform.SHOPEE, SHOPEE)
    await caixa.espelho(N_SHOPEE, SHOPEE, [("dg090.pi+a001.pi", 1)])
    erp.rede.fora = True
    f = await ler(client, c)
    assert (f["estado"], f["motivo"], f["texto"]) == (
        "sem_ficha", "erp_fora", "Não foi possível ler agora.",
    )
    # O erro não fica na memória: voltou, abre.
    erp.rede.fora = False
    assert (await ler(client, c))["estado"] == "ficha"


async def test_a_leitura_fica_60_s_na_memoria_e_o_atualizar_pula(
    db, client, erp, caixa, liberado, auth_as, make_user
):
    """A memória guarda a leitura do ERP, nunca a resposta: a máscara é de quem pede."""
    c = await caixa.conversa(IntegrationPlatform.SHOPEE, SHOPEE)
    await caixa.espelho(N_SHOPEE, SHOPEE, [("dg090.pi+a001.pi", 1)])
    assert (await ler(client, c))["cliente"]["documento"] == CPF
    uma = len(erp.rede.pedidos)
    assert uma == 3  # a lista, o resumo e a ficha da venda
    assert (await ler(client, c))["cliente"]["documento"] == CPF and len(erp.rede.pedidos) == uma
    outra = await make_user(role=UserRole.ADMIN, email=f"x-{uuid4().hex[:6]}@davinci-test.com")
    auth_as(outra)
    assert (await ler(client, c))["cliente"]["documento"] == "•••.•••.•••-••"
    assert len(erp.rede.pedidos) == uma
    await ler(client, c, atualizar=1)
    assert len(erp.rede.pedidos) == uma * 2
    # As leituras vão como pessoa comum (só leitura), nunca com o papel de administrador.
    assert {h["x-erp-role"] for h in erp.rede.cabecalhos} == {"user"}


@pytest.mark.lojas_por_pessoa
async def test_conversa_de_outra_loja_e_404(client, erp, caixa, make_user, auth_as):
    c = await caixa.conversa(IntegrationPlatform.SHOPEE, SHOPEE)
    auth_as(await make_user(role=UserRole.USER, email=f"z-{uuid4().hex[:6]}@davinci-test.com"))
    r = await client.get(f"/api/atendimento/conversas/{c.id}/ficha")
    assert r.status_code == 404
    assert erp.rede.pedidos == []
