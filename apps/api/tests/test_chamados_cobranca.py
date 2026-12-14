"""M-835 (13/12/2026, parte C da Devolução → Pedidos) — o chamado da devolução por peça cobra a
plataforma pelo custo das peças (um por pedido, pelo nº do marketplace, só quando não foi de
fábrica) e, reembolsado, cria as linhas em Pedidos › Reembolsos. A chave
CHAMADOS_COBRANCA_PLATAFORMA_ATIVA nasce DESLIGADA: desligada, nada novo vai para a plataforma.
Os exemplos são os reais do texto."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text
from structlog.testing import capture_logs

from app.config import Settings, get_settings
from app.models import Base, BlingOrder, Chamado, ChamadoMensagem, Devolution, StoreInfo, UserRole
from app.models.reembolso import Reembolso
from app.services import chamados as svc
from app.services import chamados_cobranca as cc
from app.services import chamados_devolucao as cd
from app.services import chamados_devolucao_sync as sync

pytestmark = pytest.mark.asyncio

SHOPEE = "2612041TSXF7J8"
AMAZON = "702-9728815-7495414"
ML = "2000015873341921"
LIMPEZA = {"nome": "Limpeza", "valor": 30.0}  # como a B grava (float)
PELICULA = {"nome": "Troca de película", "valor": 15.0}
TEXTO_SHOPEE = (
    "Limpeza R$ 30,00 + Troca de película R$ 15,00 (dg060) + Perdimento Relógio R$ 65,00 "
    "(a004, custo) = R$ 110,00"
)


@pytest.fixture(autouse=True)
async def _check_da_origem_como_o_modelo(db):
    """tests/test_reembolsos_m748_m751.py::test_0615_desce_e_sobe desce e sobe a 0615 no esquema
    dos testes (o da sessão): o CHECK da origem volta como a 0615 o criou, sem "chamado". Aqui
    ele volta a ser o do modelo (o que a 0636 deixa no banco)."""
    from app.models.reembolso import ORIGENS

    schema = Base.metadata.schema
    atual = await db.scalar(
        text(
            "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c"
            " JOIN pg_namespace n ON n.oid = c.connamespace"
            " WHERE n.nspname = :s AND c.conname = 'ck_reembolsos_origem_valida'"
        ),
        {"s": schema},
    )
    if atual is not None and "'chamado'" not in atual:
        lista = ", ".join(f"'{o}'" for o in ORIGENS)
        await db.execute(
            text(f'ALTER TABLE "{schema}".reembolsos DROP CONSTRAINT ck_reembolsos_origem_valida')
        )
        await db.execute(
            text(
                f'ALTER TABLE "{schema}".reembolsos ADD CONSTRAINT ck_reembolsos_origem_valida'
                f" CHECK (origem IN ({lista}))"
            )
        )
        await db.commit()


@pytest.fixture(autouse=True)
def tags_de_envio(monkeypatch):
    """A lista "Tag de envio" de Cadastros (a B grava o código VENDIDO, com a tag)."""

    async def _tags(session):
        return [".pi", ".ci", ".sp"]

    monkeypatch.setattr(cc.sku_tag_envio, "tags_de_envio", _tags)


@pytest.fixture
def chave(monkeypatch):
    """Liga/desliga a chave nova; começa como está na config (desligada)."""
    s = get_settings()

    def _f(valor: bool) -> None:
        monkeypatch.setattr(s, "chamados_cobranca_plataforma_ativa", valor)

    return _f


async def _loja(db, make_user, plataforma: str, conta: str) -> None:
    user = await make_user()
    db.add(StoreInfo(user_id=user.id, platform=plataforma, account_name=conta))
    await db.flush()


def _peca(
    pedido: str,
    codigo: str,
    nome: str,
    *,
    situacao: int,
    chegou: bool = True,
    fabrica: bool | None = False,
    servicos: list | None = None,
    custo: str | None = None,
    produto_veio: str | None = None,
    conta: str = "atlas",
    bling: str | None = None,
) -> Devolution:
    """Uma peça como a parte B (M-834) grava em devolutions."""
    d = Devolution(
        pedido_marketplace=pedido, pedido_bling=bling, conta=conta, sku=codigo, produtos=nome
    )
    for campo, valor in {
        "peca_situacao_id": situacao,
        "peca_chegou": chegou,
        "peca_fabrica": None if not chegou else fabrica,
        "peca_servicos": servicos or [],
        "peca_custo": Decimal(custo) if custo is not None else None,
        "peca_produto_veio": produto_veio,
    }.items():
        setattr(d, campo, valor)
    return d


def _kit_shopee() -> list[Devolution]:
    return [
        _peca(
            SHOPEE,
            "dg060.pi",
            "Smartwatch",
            situacao=cc.SIT_MANUTENCAO,
            servicos=[LIMPEZA, PELICULA],
        ),
        _peca(SHOPEE, "a003.pi", "Pulseira", situacao=cc.SIT_RESOLVIDO),
        _peca(SHOPEE, "a004.pi", "Relógio", situacao=cc.SIT_PERDIMENTO, custo="65.00"),
    ]


async def _salvar(db, pecas, quem="thatcher"):
    for d in pecas:
        if d.id is None:
            db.add(d)
    await db.flush()
    r = await cc.cobrar_devolucao(db, pecas, autor_nome=quem)
    await db.commit()
    return r


async def _msgs(db, ch) -> list[ChamadoMensagem]:
    return list(
        (
            await db.execute(
                select(ChamadoMensagem)
                .where(ChamadoMensagem.chamado_id == ch.id)
                .order_by(ChamadoMensagem.created_at, ChamadoMensagem.id)
            )
        ).scalars()
    )


async def _linhas(db, ch) -> list[Reembolso]:
    return list(
        (
            await db.execute(
                select(Reembolso)
                .where(Reembolso.origem_ref.like(f"chamado:{ch.id}:%"))
                .order_by(Reembolso.valor)
            )
        ).scalars()
    )


# ---------------------------------------------------------------- chave e regra


def test_chave_nasce_desligada():
    assert Settings.model_fields["chamados_cobranca_plataforma_ativa"].default is False


def test_o_que_cobra_cada_peca():
    def cobra(**kw):
        d = _peca("X", kw.pop("codigo", "p1"), kw.pop("nome", "Peça"), **kw)
        c = cc.o_que_cobrar(cc.ler_peca(d))
        return (c.valor, c.pede) if c else None

    servicos = [LIMPEZA, PELICULA]
    assert cobra(situacao=cc.SIT_MANUTENCAO, servicos=servicos) == (Decimal("45.00"), "danificado")
    assert cobra(situacao=cc.SIT_MANUTENCAO, servicos=servicos, fabrica=True) is None
    assert cobra(situacao=cc.SIT_MANUTENCAO, servicos=servicos, fabrica=None) is None
    assert cobra(situacao=cc.SIT_PERDIMENTO, custo="65") == (Decimal("65.00"), "danificado")
    assert cobra(situacao=cc.SIT_PERDIMENTO, custo="120", produto_veio="b098.99") == (
        Decimal("120.00"),
        "outro_produto",
    )
    assert cobra(situacao=cc.SIT_PERDIMENTO, custo="65", fabrica=True) is None
    assert cobra(situacao=cc.SIT_RESOLVIDO) is None
    # Não chegou: Perdimento (sem pacote) e Problemas cobram o custo; Entregue nunca.
    assert cobra(situacao=cc.SIT_PROBLEMAS, chegou=False, custo="58") == (
        Decimal("58.00"),
        "nao_chegou",
    )
    assert cobra(situacao=cc.SIT_PERDIMENTO, chegou=False, custo="58") == (
        Decimal("58.00"),
        "sem_pacote",
    )
    assert cobra(situacao=cc.SIT_ENTREGUE, chegou=False, custo="58") is None
    # Sem custo gravado não inventa valor.
    assert cobra(situacao=cc.SIT_PROBLEMAS, chegou=False) is None


def test_vale_o_valor_a_cobrar_gravado_pela_b():
    """`peca_valor_cobrar` (B) decide: igual ao daqui, as partes de sempre; 0 não cobra;
    diferente, uma parte só com o da B (o total bate com o "cobrar" da resposta do Salvar)."""
    d = _peca("X", "dg060", "Smartwatch", situacao=cc.SIT_MANUTENCAO, servicos=[LIMPEZA, PELICULA])
    d.peca_valor_cobrar = Decimal("45.00")
    c = cc.o_que_cobrar(cc.ler_peca(d))
    assert (c.valor, len(c.partes)) == (Decimal("45.00"), 2)
    d.peca_valor_cobrar = Decimal("0")
    assert cc.o_que_cobrar(cc.ler_peca(d)) is None
    d.peca_valor_cobrar = Decimal("40.00")
    c = cc.o_que_cobrar(cc.ler_peca(d))
    assert (c.valor, c.partes, c.pede) == (
        Decimal("40.00"),
        (("Manutenção Smartwatch", Decimal("40.00")),),
        cc.PEDE_DANIFICADO,
    )


def test_dividir_na_proporcao_soma_exato():
    assert cc.dividir(Decimal("110.00"), [Decimal("45"), Decimal("65")]) == [
        Decimal("45.00"),
        Decimal("65.00"),
    ]
    partes = cc.dividir(Decimal("100.00"), [Decimal("45"), Decimal("65")])
    assert partes == [Decimal("40.91"), Decimal("59.09")] and sum(partes) == Decimal("100.00")
    tres = cc.dividir(Decimal("100.00"), [Decimal("1"), Decimal("1"), Decimal("1")])
    assert sum(tres) == Decimal("100.00")


# ---------------------------------------------------------------- os exemplos reais


async def test_kit_shopee_cobra_110_e_desligada_nada_sai(db, make_user, chave):
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    pecas = _kit_shopee()
    r = await _salvar(db, pecas)
    assert (r.acao, r.valor, r.texto) == ("aberto", Decimal("110.00"), TEXTO_SHOPEE)
    ch = r.chamado
    assert (ch.pedido_marketplace, ch.origem, ch.canal, ch.plataforma, ch.valor_cobrado) == (
        SHOPEE,
        "devolucao",
        "manual",
        "shopee",
        Decimal("110.00"),
    )
    assert [(c["codigo"], c["valor"], c["situacao"]) for c in ch.cobranca] == [
        ("dg060", "45.00", "Manutenção"),
        ("a004", "65.00", "Perdimento"),
    ]
    resposta = r.para_a_resposta()
    assert resposta["valor"] == Decimal("110.00") and resposta["enviado"] is False
    msgs = await _msgs(db, ch)
    # Desligada: nenhuma abertura (nada na fila da plataforma) e o que iria fica no histórico.
    assert not [m for m in msgs if m.tipo == cd.TIPO_ABERTURA]
    assert any(cc.EVENTO_DESLIGADA in m.texto and TEXTO_SHOPEE in m.texto for m in msgs)
    assert "Bling" not in " ".join(m.texto for m in msgs)
    assert (await cd.processar_pendentes(db))["verificados"] == 0
    assert cc.peca_para_o_disparo(ch, pecas[0]) is pecas[0]
    # Salvar de novo igual (outra ordem): nada novo, o mesmo chamado.
    antes = len(msgs)
    r2 = await _salvar(db, list(reversed(pecas)))
    assert (r2.acao, r2.chamado.id) == ("igual", ch.id)
    assert len(await _msgs(db, ch)) == antes
    total = await db.scalar(select(func.count()).select_from(Chamado))
    assert total == 1


async def test_reembolsado_cria_uma_linha_por_peca_sem_duplicar(db, make_user, chave):
    chave(False)  # as linhas são internas: valem com a chave desligada
    await _loja(db, make_user, "shopee", "atlas")
    ch = (await _salvar(db, _kit_shopee())).chamado
    ch.chamado = "SPX-777"
    # O espelho do pedido: a linha leva o nº do sistema (como as da tela, G).
    db.add(
        BlingOrder(
            bling_id=91, numero="313555", numeroloja=SHOPEE, item_codigo="dg060", item_index=0
        )
    )
    await db.flush()
    assert await cc.reembolsar(db, ch, Decimal("110.00"), quem="thatcher") == 2
    await db.commit()
    linhas = await _linhas(db, ch)
    assert {x.pedido_interno for x in linhas} == {"313555"}
    assert [(x.valor, x.observacoes, x.origem, x.pedido, x.chamado) for x in linhas] == [
        (
            Decimal("45.00"),
            "Chamado reembolsado pela Shopee · dg060 Smartwatch",
            "chamado",
            SHOPEE,
            "SPX-777",
        ),
        (
            Decimal("65.00"),
            "Chamado reembolsado pela Shopee · a004 Relógio",
            "chamado",
            SHOPEE,
            "SPX-777",
        ),
    ]
    assert all(x.tipo_id is None for x in linhas)
    if hasattr(Reembolso, "situacao_id"):  # parte G (M-833)
        assert [x.situacao_id for x in linhas] == [cc.SIT_MANUTENCAO, cc.SIT_PERDIMENTO]
    # De novo: não duplica. Pagou diferente do total: na proporção do cobrado.
    assert await cc.reembolsar(db, ch, Decimal("110.00")) == 0
    assert await cc.reembolsar(db, ch, Decimal("100.00")) == 2
    await db.commit()
    assert [x.valor for x in await _linhas(db, ch)] == [Decimal("40.91"), Decimal("59.09")]
    # A linha que já ganhou conta não muda mais.
    linhas = await _linhas(db, ch)
    linhas[0].lancamento_id = uuid4()
    await db.commit()
    assert await cc.reembolsar(db, ch, Decimal("110.00")) == 1
    await db.commit()
    assert [x.valor for x in await _linhas(db, ch)] == [Decimal("40.91"), Decimal("65.00")]
    # Perdemos / sem valor: nenhuma linha.
    assert await cc.reembolsar(db, ch, Decimal("-50")) == 0
    assert await cc.reembolsar(db, ch, None) == 0


async def test_amazon_outro_produto_120_registrado_para_abrir_na_mao(db, make_user, chave):
    chave(False)
    await _loja(db, make_user, "amazon", "kia")
    pecas = [
        _peca(AMAZON, "b098.16", "Mala 16", situacao=cc.SIT_RESOLVIDO, conta="kia"),
        _peca(
            AMAZON,
            "b098.20",
            "Mala 20",
            situacao=cc.SIT_PERDIMENTO,
            custo="120.00",
            produto_veio="b098.99",
            conta="kia",
        ),
        _peca(
            AMAZON,
            "b098.24",
            "Mala 24",
            situacao=cc.SIT_MANUTENCAO,
            fabrica=True,
            servicos=[{"nome": "Roda", "valor": "40.00"}],
            conta="kia",
        ),
    ]
    r = await _salvar(db, pecas)
    assert (r.valor, r.texto) == (
        Decimal("120.00"),
        "Perdimento Mala 20 R$ 120,00 (b098.20, custo) = R$ 120,00",
    )
    [abertura] = [m for m in await _msgs(db, r.chamado) if m.tipo == cd.TIPO_ABERTURA]
    assert (abertura.status, abertura.erro) == ("registrada", "plataforma_sem_api")
    assert "SAFE-T" in abertura.texto and "R$ 120,00" in abertura.texto
    assert cc.o_que_pedir(r.cobradas) == cc.PEDE_OUTRO_PRODUTO


async def test_ml_nao_chegou_tres_pecas_em_problemas_358(db, make_user, chave):
    chave(False)
    await _loja(db, make_user, "ml", "hero")
    pecas = [
        _peca(ML, c, n, situacao=cc.SIT_PROBLEMAS, chegou=False, custo=v, conta="hero")
        for c, n, v in (
            ("x1", "Fone", "58.00"),
            ("x2", "Caixa", "130.00"),
            ("x3", "Tablet", "170.00"),
        )
    ]
    r = await _salvar(db, pecas)
    assert r.valor == Decimal("358.00")
    assert r.texto == (
        "Problemas Fone R$ 58,00 (x1, custo) + Problemas Caixa R$ 130,00 (x2, custo) + "
        "Problemas Tablet R$ 170,00 (x3, custo) = R$ 358,00"
    )
    assert cc.o_que_pedir(r.cobradas) == cc.PEDE_NAO_CHEGOU


async def test_tudo_de_fabrica_nao_abre_chamado(db, make_user, chave):
    chave(True)
    await _loja(db, make_user, "shopee", "atlas")
    pecas = [
        _peca(
            SHOPEE,
            "dg060",
            "Smartwatch",
            situacao=cc.SIT_MANUTENCAO,
            fabrica=True,
            servicos=[LIMPEZA],
        ),
        _peca(SHOPEE, "a004", "Relógio", situacao=cc.SIT_PERDIMENTO, fabrica=True, custo="65"),
    ]
    r = await _salvar(db, pecas)
    assert r.chamado is None and r.para_a_resposta() is None
    assert await db.scalar(select(func.count()).select_from(Chamado)) == 0


# ---------------------------------------------------------------- refazer e encerrar


async def test_peca_mudou_antes_da_decisao_refaz_e_sem_nada_encerra(db, make_user, chave):
    chave(True)
    await _loja(db, make_user, "shopee", "atlas")
    pecas = _kit_shopee()
    ch = (await _salvar(db, pecas)).chamado
    [abertura] = [m for m in await _msgs(db, ch) if m.tipo == cd.TIPO_ABERTURA]
    assert (abertura.status, abertura.canal, ch.canal) == ("pendente", "api", "api")
    assert abertura.texto == f"Pedimos o ressarcimento de {TEXTO_SHOPEE}."
    # A película saiu: refaz o valor (e a abertura da fila leva o texto novo).
    pecas[0].peca_servicos = [LIMPEZA]
    r = await _salvar(db, pecas)
    assert (r.acao, r.valor, r.chamado.id) == ("refeito", Decimal("95.00"), ch.id)
    await db.refresh(abertura)
    assert "R$ 95,00" in abertura.texto and abertura.status == "pendente"
    assert any(
        "Valor cobrado refeito (thatcher): de R$ 110,00 para R$ 95,00" in m.texto
        for m in await _msgs(db, ch)
    )
    # Nada mais a cobrar: Encerrado, como hoje — a abertura sai da fila.
    pecas[0].peca_situacao_id = cc.SIT_RESOLVIDO
    pecas[2].peca_situacao_id = cc.SIT_RESOLVIDO
    r = await _salvar(db, pecas)
    assert r.acao == "encerrado"
    await db.refresh(ch)
    await db.refresh(abertura)
    assert (ch.status_plataforma, ch.valor_cobrado, ch.cobranca) == (
        svc.STATUS_ENCERRADO,
        Decimal("0.00"),
        [],
    )
    assert (abertura.status, abertura.erro) == ("registrada", cd.ERRO_CONTESTACAO_CANCELADA)
    assert ch.resolvido is False  # a pessoa conclui pela aba


async def test_depois_da_decisao_o_valor_nao_muda(db, make_user, chave):
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    pecas = _kit_shopee()
    ch = (await _salvar(db, pecas)).chamado
    svc.set_status_plataforma(ch, svc.STATUS_GANHAMOS)
    await db.commit()
    pecas[0].peca_servicos = [LIMPEZA]
    r = await _salvar(db, pecas)
    assert (r.acao, r.valor) == ("decidido", Decimal("110.00"))
    await db.refresh(ch)
    assert ch.valor_cobrado == Decimal("110.00")
    assert any("depois da decisão" in m.texto for m in await _msgs(db, ch))


async def test_chamado_da_tela_antiga_e_reaproveitado_sem_reenviar(db, make_user, chave):
    """Um por pedido: o chamado que a tela antiga abriu pelo motivo (pelo nº do sistema) leva o
    valor; a contestação que já saiu não sai de novo, mesmo com a chave ligada."""
    chave(True)
    await _loja(db, make_user, "shopee", "atlas")
    antigo = Chamado(
        origem="devolucao",
        canal="api",
        pedido_bling="300001",
        plataforma="shopee",
        conta="atlas",
        observacao="Aberto automaticamente pela devolução — motivo: Danificado (outros)",
    )
    db.add(antigo)
    await db.flush()
    enviada = svc.nova_mensagem(
        antigo,
        texto="contestação antiga",
        tipo=cd.TIPO_ABERTURA,
        autor_nome=svc.AUTOR_SISTEMA,
        status="enviada",
    )
    db.add(enviada)
    await db.commit()
    pecas = _kit_shopee()
    for d in pecas:
        d.pedido_bling = "300001"
    r = await _salvar(db, pecas)
    assert (r.chamado.id, r.acao) == (antigo.id, "refeito")
    await db.refresh(enviada)
    assert (enviada.status, enviada.texto) == ("enviada", "contestação antiga")
    msgs = await _msgs(db, antigo)
    assert len([m for m in msgs if m.tipo == cd.TIPO_ABERTURA]) == 1
    assert any("NÃO foi mandado de novo" in m.texto for m in msgs)
    assert any("passa a cobrar neste chamado" in m.texto for m in msgs)


# ---------------------------------------------------------------- chave ligada: o disparo


async def test_ligada_o_disparo_leva_o_motivo_da_situacao_e_o_valor(
    db, make_user, chave, monkeypatch
):
    chave(True)
    await _loja(db, make_user, "shopee", "atlas")
    pecas = _kit_shopee()
    ch = (await _salvar(db, pecas)).chamado
    visto = {}

    async def _shopee(session, ch_, dev, fotos, texto, **kw):
        visto.update(motivo=dev.motivo_devolucao, texto=texto, sku=dev.sku)
        return "RET-1", "physical damage"

    async def _nao_segura(*a, **kw):
        return False

    monkeypatch.setattr(cd, "_disparar_shopee", _shopee)
    monkeypatch.setattr(cd, "_conferir_motivo", _nao_segura)
    dev = await db.get(Devolution, pecas[0].id)
    msg = await cd._disparar(db, ch, dev)
    await db.commit()
    assert msg.status == "enviada" and ch.chamado == "RET-1"
    # A linha real vai para o disparo (o código vendido, com a tag, como hoje).
    assert visto["motivo"] == "danificado (outros)" and visto["sku"] == "dg060.pi"
    assert "Valor do prejuízo a ressarcir: R$ 110,00." in visto["texto"]
    assert visto["texto"].endswith("Solicitamos a análise do caso.")
    # A linha real não ganhou motivo nenhum (a tela antiga não vê nada novo).
    await db.refresh(dev)
    assert dev.motivo_devolucao is None


async def test_motivo_equivalente_por_situacao(db, make_user, chave):
    chave(True)
    ch = Chamado(origem="devolucao", canal="api")
    dev = Devolution(conta="x", condicao_produto="Novo")
    for pede, motivo, condicao in (
        (cc.PEDE_DANIFICADO, "danificado (outros)", "Novo"),
        (cc.PEDE_OUTRO_PRODUTO, "golpe", "Novo"),
        (cc.PEDE_NAO_CHEGOU, "não recebido", "Novo"),
        (cc.PEDE_SEM_PACOTE, "não recebido", "Não devolvido"),
    ):
        ch.cobranca = [{"peca": "1", "valor": "10.00", "pede": pede}]
        p = cc.peca_para_o_disparo(ch, dev)
        assert (p.motivo_devolucao, p.condicao_produto) == (motivo, condicao), pede
        assert svc.motivo_pede_chamado(p)
    # O mais forte vence no pedido com várias peças.
    ch.cobranca = [
        {"peca": "1", "valor": "10.00", "pede": cc.PEDE_DANIFICADO},
        {"peca": "2", "valor": "10.00", "pede": cc.PEDE_OUTRO_PRODUTO},
    ]
    assert cc.peca_para_o_disparo(ch, dev).motivo_devolucao == "golpe"
    chave(False)
    assert cc.peca_para_o_disparo(ch, dev) is dev
    # Chamado da tela antiga (sem cobrança): a própria linha, ligada ou não.
    chave(True)
    ch.cobranca = None
    assert cc.peca_para_o_disparo(ch, dev) is dev
    assert cc.com_o_valor(ch, "texto") == "texto"


# ---------------------------------------------------------------- quem grava o Valor


async def test_resolver_e_coluna_valor_criam_as_linhas(db, make_user, auth_as, client, chave):
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    ch = (await _salvar(db, _kit_shopee())).chamado
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    r = await client.patch(f"/api/chamados/{ch.id}", json={"valor_recuperado": "100.00"})
    assert r.status_code == 200, r.text
    assert [x.valor for x in await _linhas(db, ch)] == [Decimal("40.91"), Decimal("59.09")]
    r = await client.post(
        f"/api/chamados/{ch.id}/resolver", json={"resolvido": True, "valor_recuperado": 110}
    )
    assert r.status_code == 200, r.text
    linhas = (
        (
            await db.execute(
                select(Reembolso.valor)
                .where(Reembolso.origem_ref.like(f"chamado:{ch.id}:%"))
                .order_by(Reembolso.valor)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    assert linhas == [Decimal("45.00"), Decimal("65.00")]
    # Perdemos (valor negativo): nada novo.
    outro = (
        await _salvar(
            db, [_peca("2612099ABC", "a004", "Relógio", situacao=cc.SIT_PERDIMENTO, custo="65")]
        )
    ).chamado
    r = await client.post(
        f"/api/chamados/{outro.id}/resolver", json={"resolvido": True, "valor_recuperado": -65}
    )
    assert r.status_code == 200, r.text
    assert await _linhas(db, outro) == []


async def _check_da_origem(db, origens) -> None:
    schema = Base.metadata.schema
    lista = ", ".join(f"'{o}'" for o in origens)
    await db.execute(
        text(f'ALTER TABLE "{schema}".reembolsos DROP CONSTRAINT ck_reembolsos_origem_valida')
    )
    await db.execute(
        text(
            f'ALTER TABLE "{schema}".reembolsos ADD CONSTRAINT ck_reembolsos_origem_valida'
            f" CHECK (origem IN ({lista}))"
        )
    )
    await db.commit()


async def test_linha_recusada_pelo_banco_nao_derruba_o_valor(db, make_user, auth_as, client, chave):
    """Uma trava do banco que não é "a linha já existe" (aqui, o CHECK sem "chamado") não fica
    calada (log de erro) e não derruba quem chamou: o Valor grava como hoje, só sem as linhas."""
    from app.models.reembolso import ORIGENS

    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    ch = (await _salvar(db, _kit_shopee())).chamado
    await _check_da_origem(db, [o for o in ORIGENS if o != "chamado"])
    try:
        auth_as(await make_user(role=UserRole.ADMIN))
        with capture_logs() as logs:
            r = await client.patch(f"/api/chamados/{ch.id}", json={"valor_recuperado": "100.00"})
        assert r.status_code == 200, r.text
        assert Decimal(str(r.json()["valor_recuperado"])) == Decimal("100.00")
        assert await _linhas(db, ch) == []
        recusadas = [x for x in logs if x["event"] == "chamado_cobranca_linha_recusada"]
        assert len(recusadas) == 2 and all(x["log_level"] == "error" for x in recusadas)
    finally:
        await db.rollback()
        await _check_da_origem(db, ORIGENS)


async def test_chamado_sem_cobranca_nao_cria_linha(db, make_user, auth_as, client):
    """O chamado de hoje (sem cobrança) segue igual: gravar o Valor não cria linha."""
    ch = Chamado(origem="devolucao", canal="manual", pedido_marketplace="2612000OLD")
    db.add(ch)
    await db.commit()
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.post(
        f"/api/chamados/{ch.id}/resolver", json={"resolvido": True, "valor_recuperado": 80}
    )
    assert r.status_code == 200, r.text
    total = await db.scalar(select(func.count()).select_from(Reembolso))
    assert total == 0


async def test_compensacao_lida_da_plataforma_cria_as_linhas(db, make_user, chave):
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    ch = (await _salvar(db, _kit_shopee())).chamado
    svc.set_status_plataforma(ch, svc.STATUS_GANHAMOS)
    await sync._encerrado_na_plataforma(db, ch, "ganhamos", valor=Decimal("110.00"))
    await db.commit()
    assert [x.valor for x in await _linhas(db, ch)] == [Decimal("45.00"), Decimal("65.00")]
    # Ganhamos sem valor lido: não inventa (espera a pessoa gravar o Valor).
    ch2 = (
        await _salvar(
            db, [_peca("2612099XYZ", "a004", "Relógio", situacao=cc.SIT_PERDIMENTO, custo="65")]
        )
    ).chamado
    await sync._encerrado_na_plataforma(db, ch2, "ganhamos", valor=None)
    await db.commit()
    assert await _linhas(db, ch2) == []


# ---------------------------------------------------------------- migration 0636

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _migracao():
    spec = importlib.util.spec_from_file_location(
        "migration_0636", _VERSOES / "0636_chamados_valor_cobrado.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _passo(db, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def _colunas(db, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT column_name, data_type, is_nullable FROM information_schema.columns"
                    " WHERE table_schema = :s AND table_name = 'chamados'"
                    " AND column_name IN ('valor_cobrado', 'cobranca') ORDER BY column_name"
                ),
                {"s": schema},
            )
        ).all()
    ]


async def _check(db, schema: str) -> str:
    return (
        await db.execute(
            text(
                "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c"
                " JOIN pg_namespace n ON n.oid = c.connamespace"
                " WHERE n.nspname = :s AND c.conname = 'ck_reembolsos_origem_valida'"
            ),
            {"s": schema},
        )
    ).scalar_one()


async def test_migration_0636_sobe_igual_ao_modelo_e_desce(db):
    mod = _migracao()
    assert mod.revision == "0636_chamados_valor_cobrado"
    modelo = Base.metadata.schema
    r = f"{modelo}_m0636"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    await db.execute(text(f'CREATE TABLE "{r}".chamados (id int PRIMARY KEY)'))
    await db.execute(
        text(
            f'CREATE TABLE "{r}".reembolsos (id int PRIMARY KEY, origem text,'
            " CONSTRAINT ck_reembolsos_origem_valida CHECK (origem IN"
            " ('tela', 'migrado', 'manutencao', 'garantia', 'automatico')))"
        )
    )
    await db.execute(text(f"INSERT INTO \"{r}\".reembolsos VALUES (1, 'tela')"))  # noqa: S608 - schema do teste
    await db.commit()
    mod.SCHEMA = r
    try:
        await _passo(db, mod, "upgrade")
        esperado = [("cobranca", "jsonb", "YES"), ("valor_cobrado", "numeric", "YES")]
        assert await _colunas(db, r) == await _colunas(db, modelo) == esperado
        assert await _check(db, r) == await _check(db, modelo)
        assert "'chamado'" in await _check(db, r)
        await db.execute(text(f"INSERT INTO \"{r}\".reembolsos VALUES (2, 'chamado')"))  # noqa: S608 - schema do teste
        await db.execute(
            text(f'INSERT INTO "{r}".chamados (id, valor_cobrado) VALUES (7, 110.00)')  # noqa: S608 - schema do teste
        )
        await db.commit()
        # Chamado com o valor cobrado: descer apagaria → recusa e nada muda.
        with pytest.raises(RuntimeError, match="0636: 1 chamado"):
            await _passo(db, mod, "downgrade")
        await db.rollback()
        assert await _colunas(db, r) == esperado
        assert "'chamado'" in await _check(db, r)
        # Também pela lista das peças (cobranca) sem o valor.
        await db.execute(
            text(f"UPDATE \"{r}\".chamados SET valor_cobrado = NULL, cobranca = '[]'")  # noqa: S608 - schema do teste
        )
        await db.commit()
        with pytest.raises(RuntimeError, match="0636: 1 chamado"):
            await _passo(db, mod, "downgrade")
        await db.rollback()
        await db.execute(text(f'UPDATE "{r}".chamados SET cobranca = NULL'))  # noqa: S608 - schema do teste
        await db.commit()
        # Sem cobrança e COM a linha "chamado" em Reembolsos: desce, nada apagado.
        await _passo(db, mod, "downgrade")
        assert await _colunas(db, r) == []
        assert "'chamado'" not in await _check(db, r)
        total = (await db.execute(text(f'SELECT count(*) FROM "{r}".reembolsos'))).scalar()  # noqa: S608 - schema do teste
        assert total == 2  # nada apagado (a linha "chamado" ficou)
    finally:
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()


# ---------------------------------------------------------------- o gancho da B (contrato §5)


async def test_gancho_da_b_devolve_o_pedaco_chamado_da_resposta(db, make_user, chave):
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    quem = await make_user()
    quem.name = "Ana Devolução"
    pecas = _kit_shopee()
    for d in pecas:
        d.pedido_bling = "313700"
        d.peca_salva_por = quem.id
        db.add(d)
    await db.flush()
    r = await cc.depois_de_gravar(db, "313700", pecas=pecas, motivo="salvar")
    await db.commit()
    assert r["texto"] == TEXTO_SHOPEE and r["valor"] == 110.0 and isinstance(r["valor"], float)
    assert (r["acao"], r["enviado"]) == ("aberto", False)
    ch = await db.get(Chamado, r["chamado_id"])
    assert any("(Ana Devolução)" in m.texto for m in await _msgs(db, ch))
    # A Manutenção finalizada pela F (Resolvido, mantém serviços e valor): o chamado não muda.
    pecas[0].peca_situacao_id = cc.SIT_RESOLVIDO
    pecas[0].peca_valor_cobrar = Decimal("45.00")
    r = await cc.depois_de_gravar(db, "313700", pecas=pecas, motivo="manutencao")
    await db.commit()
    assert (r["acao"], r["valor"]) == ("igual", 110.0)
    # Pedido sem peça nenhuma: nada.
    assert await cc.depois_de_gravar(db, "999999", pecas=[], motivo="peca") is None


async def test_gancho_com_erro_nao_desfaz_as_pecas(db, make_user, chave, monkeypatch):
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")

    async def _quebra(session, pecas, **kw):
        session.add(Chamado(origem="devolucao", canal="manual", pedido_marketplace=SHOPEE))
        await session.flush()
        raise RuntimeError("quebrou")

    monkeypatch.setattr(cc, "cobrar_devolucao", _quebra)
    pecas = _kit_shopee()
    for d in pecas:
        db.add(d)
    await db.flush()
    r = await cc.depois_de_gravar(db, "313701", pecas=pecas, motivo="salvar")
    await db.commit()
    assert (r["acao"], r["texto"], r["valor"], r["chamado_id"]) == ("erro", cc.FALHOU, 110.0, None)
    # As peças ficaram; o chamado do meio do erro não.
    assert await db.scalar(select(func.count()).select_from(Devolution)) == 3
    assert await db.scalar(select(func.count()).select_from(Chamado)) == 0


async def test_ligada_enviado_so_quando_vai_para_a_fila_da_api(db, make_user, chave):
    chave(True)
    await _loja(db, make_user, "shopee", "atlas")
    await _loja(db, make_user, "amazon", "kia")
    r = await _salvar(db, _kit_shopee())
    assert r.para_a_resposta()["enviado"] is True
    amazon = [
        _peca(AMAZON, "b098.20", "Mala 20", situacao=cc.SIT_PERDIMENTO, custo="120.00", conta="kia")
    ]
    r = await _salvar(db, amazon)
    assert r.para_a_resposta()["enviado"] is False  # Amazon: abrir na mão


async def test_peca_com_linha_da_manutencao_nao_ganha_outra(db, make_user, chave):
    """M-838 (F), item B: a peça que já tem a linha de origem "manutencao" (M-749, pelo Valor;
    `lancamento_id` = a peça) fica com ela; a C cria só a das outras (na proporção de sempre)."""
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    pecas = _kit_shopee()
    ch = (await _salvar(db, pecas)).chamado
    db.add(
        Reembolso(
            pedido=SHOPEE,
            valor=Decimal("45.00"),
            origem="manutencao",
            origem_ref=f"devolucao:{pecas[0].id}",
            lancamento_id=pecas[0].id,
            data=datetime.now(UTC),
        )
    )
    await db.commit()
    assert await cc.reembolsar(db, ch, Decimal("110.00")) == 1
    await db.commit()
    assert [(x.valor, x.observacoes) for x in await _linhas(db, ch)] == [
        (Decimal("65.00"), "Chamado reembolsado pela Shopee · a004 Relógio")
    ]
    # A linha da Manutenção excluída na tela não segura: a C cria a dela.
    m = (await db.execute(select(Reembolso).where(Reembolso.origem == "manutencao"))).scalar_one()
    m.excluido_em = datetime.now(UTC)
    await db.commit()
    assert await cc.reembolsar(db, ch, Decimal("110.00")) == 1
    await db.commit()
    assert [x.valor for x in await _linhas(db, ch)] == [Decimal("45.00"), Decimal("65.00")]


# ---------------------------------------------------------------- achados da revisão (13/12)


async def test_chamado_concluido_nao_ganha_um_segundo(db, make_user, chave, auth_as, client):
    """O chamado concluído (Resolver) continua sendo O chamado do pedido: a peça que muda depois
    (a F finaliza a Manutenção, a E troca a situação) não abre outro nem duplica Reembolsos."""
    chave(True)
    await _loja(db, make_user, "shopee", "atlas")
    pecas = _kit_shopee()
    ch = (await _salvar(db, pecas)).chamado
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.post(
        f"/api/chamados/{ch.id}/resolver", json={"resolvido": True, "valor_recuperado": 110}
    )
    assert r.status_code == 200, r.text
    await db.refresh(ch)  # o /resolver gravou por outra sessão
    pecas[0].peca_servicos = [LIMPEZA]
    r = await _salvar(db, pecas)
    assert (r.acao, r.chamado.id, r.valor) == ("decidido", ch.id, Decimal("110.00"))
    assert await db.scalar(select(func.count()).select_from(Chamado)) == 1
    assert len(await _linhas(db, ch)) == 2


async def test_encerrado_pela_cobranca_volta_quando_ha_o_que_cobrar(db, make_user, chave):
    """O Encerrado que a própria C pôs (nada sobrou, sem decisão) não trava: marcou fábrica por
    engano e corrigiu → sai do Encerrado e cobra de novo."""
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    a004 = _peca(SHOPEE, "a004", "Relógio", situacao=cc.SIT_PERDIMENTO, custo="65")
    ch = (await _salvar(db, [a004])).chamado
    a004.peca_fabrica = True
    assert (await _salvar(db, [a004])).acao == "encerrado"
    await db.refresh(ch)
    assert ch.status_plataforma == svc.STATUS_ENCERRADO
    a004.peca_fabrica = False
    r = await _salvar(db, [a004])
    assert (r.acao, r.chamado.id, r.valor) == ("refeito", ch.id, Decimal("65.00"))
    await db.refresh(ch)
    assert (ch.status_plataforma, ch.valor_cobrado) == (None, Decimal("65.00"))
    assert any("Chamado saiu de Encerrado" in m.texto for m in await _msgs(db, ch))
    # O Encerrado da plataforma (com cobrança gravada) segue decidido.
    svc.set_status_plataforma(ch, svc.STATUS_ENCERRADO)
    await db.commit()
    a004.peca_custo = Decimal("70")
    assert (await _salvar(db, [a004])).acao == "decidido"


def test_dividir_centavos_nunca_negativo():
    partes = cc.dividir(Decimal("0.02"), [Decimal("10")] * 4)
    assert sum(partes) == Decimal("0.02") and all(p >= 0 for p in partes)
    assert cc.dividir(Decimal("100.00"), [Decimal("1")] * 3) == [
        Decimal("33.34"),
        Decimal("33.33"),
        Decimal("33.33"),
    ]


async def test_pagou_centavos_nao_cria_linha_zerada(db, make_user, chave):
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    ch = (await _salvar(db, _kit_shopee())).chamado
    assert await cc.reembolsar(db, ch, Decimal("0.01")) == 1
    await db.commit()
    assert [x.valor for x in await _linhas(db, ch)] == [Decimal("0.01")]


async def test_ligada_abertura_que_falhou_nao_volta_para_a_fila(db, make_user, chave):
    chave(True)
    await _loja(db, make_user, "shopee", "atlas")
    pecas = _kit_shopee()
    ch = (await _salvar(db, pecas)).chamado
    [abertura] = [m for m in await _msgs(db, ch) if m.tipo == cd.TIPO_ABERTURA]
    abertura.status = "falhou"
    await db.commit()
    pecas[0].peca_servicos = [LIMPEZA]
    r = await _salvar(db, pecas)
    assert (r.acao, r.enviado) == ("refeito", False)
    await db.refresh(abertura)
    assert abertura.status == "falhou"
    assert any("está como falhou e fica como está" in m.texto for m in await _msgs(db, ch))


async def test_valor_cobrado_na_saida_e_observacao_refeita(db, make_user, chave, auth_as, client):
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    pecas = _kit_shopee()
    ch = (await _salvar(db, pecas)).chamado
    assert ch.observacao == "Aberto pela devolução por peça — cobra R$ 110,00 da plataforma"
    pecas[0].peca_servicos = [LIMPEZA]
    await _salvar(db, pecas)
    await db.refresh(ch)
    assert ch.observacao == "Aberto pela devolução por peça — cobra R$ 95,00 da plataforma"
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.patch(f"/api/chamados/{ch.id}", json={"observacao": ch.observacao})
    assert r.status_code == 200, r.text
    assert Decimal(str(r.json()["valor_cobrado"])) == Decimal("95.00")


# ---------------------------------------------------------------- com as colunas da B (M-834)

_COM_A_B = pytest.mark.skipif(
    not hasattr(Devolution, "peca_situacao_id"), reason="as colunas peca_* chegam com a B (M-834)"
)


@_COM_A_B
async def test_com_a_b_uma_peca_so_le_as_outras_do_pedido(db, make_user, chave):
    """A E e a F mandam só a peça mexida: a C lê as outras do pedido no banco."""
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    pecas = _kit_shopee()
    for d in pecas:
        d.pedido_bling = " 313800 "
        db.add(d)
    await db.commit()
    # O Salvar manda todas (na ordem da janela); a E manda só a peça mexida e nada muda.
    r = await cc.depois_de_gravar(db, "313800", pecas=pecas, motivo="salvar")
    await db.commit()
    assert (r["acao"], r["valor"], r["texto"]) == ("aberto", 110.0, TEXTO_SHOPEE)
    r = await cc.depois_de_gravar(db, "313800", pecas=[pecas[2]], motivo="peca")
    await db.commit()
    assert (r["acao"], r["valor"], r["texto"]) == ("igual", 110.0, TEXTO_SHOPEE)
    # A E troca a004 para Resolvido: refaz para 45 lendo a dg060 do banco.
    pecas[2].peca_situacao_id = cc.SIT_RESOLVIDO
    pecas[2].peca_valor_cobrar = Decimal("0")
    r = await cc.depois_de_gravar(db, "313800", pecas=[pecas[2]], motivo="peca")
    await db.commit()
    assert (r["acao"], r["valor"]) == ("refeito", 45.0)
    pecas[2].peca_situacao_id = cc.SIT_PERDIMENTO
    pecas[2].peca_valor_cobrar = Decimal("65")
    r = await cc.depois_de_gravar(db, "313800", pecas=[pecas[2]], motivo="peca")
    await db.commit()
    assert (r["acao"], r["texto"]) == ("refeito", TEXTO_SHOPEE)
    # A F finaliza a Manutenção (Resolvido, mantém serviços e valor): o chamado não muda.
    pecas[0].peca_situacao_id = cc.SIT_RESOLVIDO
    pecas[0].peca_valor_cobrar = Decimal("45.00")
    r = await cc.depois_de_gravar(db, "313800", pecas=[pecas[0]], motivo="manutencao")
    assert (r["acao"], r["valor"]) == ("igual", 110.0)


@_COM_A_B
async def test_com_a_b_pedido_em_dobro_conta_as_pecas_dos_dois(db, make_user, chave):
    """O mesmo nº do marketplace em dois pedidos do sistema: salvar o 2º (sem nada a cobrar)
    não encerra o chamado que cobra o 1º."""
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    a = _peca(SHOPEE, "a004", "Relógio", situacao=cc.SIT_PERDIMENTO, custo="65", bling="313601")
    b = _peca(SHOPEE, "a003", "Pulseira", situacao=cc.SIT_RESOLVIDO, bling="313602")
    db.add_all([a, b])
    await db.commit()
    r1 = await cc.depois_de_gravar(db, "313601", pecas=[a], motivo="salvar")
    r2 = await cc.depois_de_gravar(db, "313602", pecas=[b], motivo="salvar")
    await db.commit()
    assert (r1["acao"], r2["acao"], r2["chamado_id"], r2["valor"]) == (
        "aberto",
        "igual",
        r1["chamado_id"],
        65.0,
    )


@_COM_A_B
async def test_com_a_b_numero_repetido_de_outro_ano_nao_entra(db, make_user, chave):
    """O nº do pedido se repete entre anos: as peças de OUTRO pedido do Bling com o mesmo número
    não entram na cobrança deste (`peca_bling_id`, como a B)."""
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    velha = _peca("2512010VELHO", "a004.pi", "Relógio", situacao=cc.SIT_PERDIMENTO, custo="65")
    nova = _peca(SHOPEE, "dg060.pi", "Smartwatch", situacao=cc.SIT_MANUTENCAO, servicos=[LIMPEZA])
    velha.pedido_bling, velha.peca_bling_id = "313900", 111
    nova.pedido_bling, nova.peca_bling_id = "313900", 222
    db.add_all([velha, nova])
    await db.commit()
    r = await cc.depois_de_gravar(db, "313900", pecas=[nova], motivo="salvar")
    await db.commit()
    assert (r["valor"], r["texto"]) == (30.0, "Limpeza R$ 30,00 (dg060) = R$ 30,00")


async def test_chamado_de_outro_pedido_com_o_mesmo_numero_nao_vale(db, make_user, chave):
    """O nº do sistema se repete entre anos: o chamado concluído do pedido de 2025 com o mesmo
    nº (outro nº do marketplace) não é o deste pedido; este ganha o seu."""
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    velho = Chamado(
        origem="devolucao",
        canal="api",
        plataforma="shopee",
        conta="atlas",
        pedido_bling="313555",
        pedido_marketplace="2501010VELHO",
        resolvido=True,
    )
    db.add(velho)
    await db.commit()
    pecas = _kit_shopee()
    for p in pecas:
        p.pedido_bling = "313555"
    r = await _salvar(db, pecas)
    assert r.acao == "aberto" and r.chamado.id != velho.id
    assert r.chamado.pedido_marketplace == SHOPEE


async def test_erro_na_propria_regra_nao_desfaz_o_salvar(db, make_user, chave, monkeypatch):
    """O erro que vem da regra (ler a peça) também não escapa do gancho: o Salvar da B segue e
    a resposta avisa."""
    chave(False)
    await _loja(db, make_user, "shopee", "atlas")
    pecas = _kit_shopee()
    db.add_all(pecas)
    await db.flush()

    def _quebra(*a, **k):
        raise ValueError("regra quebrada")

    monkeypatch.setattr(cc, "ler_peca", _quebra)
    r = await cc.depois_de_gravar(db, "313555", pecas=pecas, motivo="salvar")
    assert r is not None and (r["acao"], r["texto"], r["valor"]) == ("erro", cc.FALHOU, 0.0)
    await db.commit()
    assert all(p.id is not None for p in pecas)
