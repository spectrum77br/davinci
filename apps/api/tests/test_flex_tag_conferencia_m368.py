"""M-368 (03/12/2026): a conferência da tag por conta do Flex.

GET /api/flex/tag-por-conta: só administrador e só leitura; a conta é a da rodada de observar
(M-365), e "diferente de hoje" é contra o mesmo motor pelo local único. Plataformas falsas.
"""

from __future__ import annotations

import io
import re
from dataclasses import replace
from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

from app.config import get_settings
from app.main import app
from app.models import (
    Base,
    FlexAnuncioEstado,
    FlexTagConta,
    FlexTagLeitura,
    Product,
    StoreInfo,
    StoreInfoFlex,
    UserRole,
)
from app.routers import flex_conferencia as rota
from app.security.jwt import issue_session_token
from app.services import flex_conferencia as conf
from app.services import flex_motor, flex_tag_conta
from app.services.flex_local import TagDaConta
from app.services.flex_motor import (
    VINCULO_MORTO,
    VINCULO_SEM,
    Anuncio,
    ConfigFlex,
    SaldoSp,
    Variacao,
    decidir,
    decidir_lote,
)
from app.services.flex_tag_conta import AnuncioTag
from tests import test_flex_tag_conta_m365 as m365
from tests.test_flex_textos import _an

ROTA = "/api/flex/tag-por-conta"
SBC = m365.SBC
c = m365.c  # as contas, os produtos e os anúncios da M-365
NUMEROS = (
    "anuncios", "ligados_hoje", "sem_leitura", "ligaria", "desligaria", "diferente_de_hoje",
)  # fmt: skip
MOTIVOS = ("falta_de_saldo", "sem_vinculo", "sem_produto_na_tag", "outros")


@pytest.fixture
async def ler(c, client, make_user, auth_as):
    """A resposta da rota, como administrador; `contas` e `anuncios` por nome."""
    auth_as(await make_user(role=UserRole.ADMIN))

    async def _ler(**filtros):
        await c.db.commit()
        r = await client.get(ROTA, params=filtros)
        assert r.status_code == 200, r.text
        assert "bling" not in r.text.lower()
        d = r.json()
        return SimpleNamespace(
            **{k: v for k, v in d.items() if k not in ("contas", "anuncios")},
            linhas=d["contas"],
            contas={f"{x['plataforma']} {x['conta']}": x for x in d["contas"]},
            anuncios=d["anuncios"],
        )

    return _ler


async def _rodar(c) -> None:
    await c.db.commit()
    for _ in range(2):  # a 2ª rodada já decide com o estado lido na 1ª
        assert (await flex_motor.rodar_motor())["rodou"]


async def _leitura(c, conta, **observados) -> None:
    """O que a rodada de observar leu numa conta que o robô não move hoje."""
    for ext, visto in observados.items():
        c.db.add(
            FlexTagLeitura(
                integration_id=c.iid[conta],
                external_id=ext,
                observado=visto,
                reler_em=datetime.now(UTC),
            )
        )


def _tira_da_lista(c, conta) -> None:
    contas = get_settings().flex_contas.split(",")
    contas.remove(str(c.iid[conta]))
    c.mp.setattr(get_settings(), "flex_contas", ",".join(contas))


# ---- Quem vê e o endereço ------------------------------------------------------------------------


async def test_so_administrador(client, db, make_user, auth_as):
    user = await make_user(permissions={"logistica": {"view": True, "edit": True}})
    auth_as(user)
    for user.name in ("churchill", "outro"):  # um vê a tela do Flex; o outro, nem ela
        await db.commit()
        for formato in ("json", "xlsx"):
            assert (await client.get(ROTA, params={"formato": formato})).status_code == 403


async def test_abre_no_navegador_do_administrador_e_nenhuma_rota_do_flex_engole(client, make_user):
    caminhos = [getattr(r, "path", "") for r in app.routes]
    assert next(p for p in caminhos if p.startswith("/api/flex/")) == ROTA
    assert (await client.get(ROTA)).status_code == 401
    user = await make_user(role=UserRole.ADMIN)
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    for formato in ("json", "xlsx"):
        assert (await client.get(ROTA, params={"formato": formato})).status_code == 200


# ---- O exemplo e a mesma conta da rodada de observar ---------------------------------------------


async def test_exemplo_do_pedido(c, db, ler):
    await m365._exemplo(c)
    await c.conta("vortan", None, "shopee")
    await c.anuncio("vortan", "900", "dg010.pi", flex=True)
    await _rodar(c)
    await flex_tag_conta.observar()
    d = await ler()

    assert (d.chave, d.modo, d.local) == ("observar", "observar", {"cidade": SBC, "tag": ".sp"})
    assert [(x["plataforma"], x["conta"]) for x in d.linhas] == [
        *(("ML", n) for n in ("atlas", "fiore", "m1", "m2", "m3", "poofy")),
        *(("Shopee", f"loja{n}") for n in range(8)),
        ("Shopee", "vortan"),
    ]
    iguais = [x for x in d.linhas if x["tag"] == ".sp"]
    assert len(iguais) == 10
    assert {(x["situacao"], x["diferente_de_hoje"]) for x in iguais} == {("Igual a hoje", 0)}
    assert d.contas["ML atlas"] == {
        "plataforma": "ML",
        "conta": "atlas",
        "tag": ".sp",
        "cidade_tag": SBC,
        "cidade_saida": SBC,
        "anuncios": 9,
        "ligados_hoje": 5,
        "sem_leitura": 1,
        "ligaria": 1,
        "desligaria": 4,
        "diferente_de_hoje": 0,
        "situacao": "Igual a hoje",
        "tag_em_uso": "—",
        "desde": "—",
        "espera_liberacao": "—",
        "falta_de_saldo": 3,
        "sem_vinculo": 0,
        "sem_produto_na_tag": 1,
        "outros": 0,
    }
    assert d.contas["ML poofy"]["situacao"] == "Muda"
    assert d.contas["ML poofy"]["cidade_saida"] == "SALTINHO - SP"
    assert {x["cidade_tag"] for x in d.linhas if x["plataforma"] == "Shopee"} == {"—"}
    vortan = d.contas["Shopee vortan"]
    assert (vortan["tag"], vortan["situacao"]) == ("—", "Sem tag: não mexe")
    assert (vortan["anuncios"], vortan["ligados_hoje"]) == (1, 1)  # o robô a move hoje
    assert {vortan[k] for k in (*NUMEROS[2:], *MOTIVOS)} == {"—"}
    assert d.avisos[0] == "O robô move hoje e ficaria de fora: Shopee vortan (sem tag)."

    # O que a rodada de observar guarda sai da mesma conta (na hora seguinte, com o que ela leu).
    await db.rollback()
    await flex_tag_conta.observar()
    d = await ler()
    contas = await c.calcular()
    guardado = {x.store_info_id: x for x in (await db.execute(select(FlexTagConta))).scalars()}
    for x in contas.values():
        g, linha = guardado[x.store_id], d.contas[f"{conf.ROTULOS[x.plataforma]} {x.conta}"]
        if x.motivo is None:
            assert (g.ligaria, g.desligaria, g.sem_leitura) == (
                linha["ligaria"], linha["desligaria"], linha["sem_leitura"],
            )  # fmt: skip
            assert sum(linha[k] for k in MOTIVOS) == linha["desligaria"]
    assert re.fullmatch(r"\d\d/\d\d/\d{4} \d\d:\d\d", d.ultima_rodada)
    assert (d.contas["ML poofy"]["ligaria"], d.contas["ML poofy"]["desligaria"]) == (1, 1)
    assert d.contas["ML poofy"]["diferente_de_hoje"] == 2

    # A atlas com .cd.
    await db.execute(
        update(StoreInfoFlex)
        .where(StoreInfoFlex.store_info_id == contas["atlas"].store_id)
        .values(flex_tag_id=c.tags[".cd"])
    )
    d = await ler()
    sai = f"Sai de {SBC}; a tag é de Saltinho"
    assert d.contas["ML atlas"]["situacao"] == sai
    assert d.avisos[0] == f"O robô move hoje e ficaria de fora: ML atlas (s{sai[1:]})."


# ---- Situação e avisos ---------------------------------------------------------------------------


async def test_cada_situacao_e_os_avisos(c, db, ler):
    await c.conta("igual", ".sp")
    await c.conta("muda", ".cd", origem="Saltinho")
    await c.conta("sem tag", None)
    await c.conta("fora da lista", ".sp")
    _tira_da_lista(c, "fora da lista")
    await c.conta("sem integracao", ".sp", integracao=False)
    await c.conta("dupla1", ".sp")
    await c.conta("dupla2", ".pi", integracao="dupla1")
    await c.conta("sem flex", ".sp", ativo=False)
    await c.conta("sem cidade", ".ra")
    await c.tag(".ci")
    await c.conta("sem cidade 2", ".ci", integracao=False)
    await c.conta("nao lida", ".sp", origem=None)
    await c.conta("saltinho", ".sp", origem="Saltinho")
    await c.conta("arquivada", ".sp", archived_at=datetime.now(UTC))
    await c.conta("loja", ".sp", "shopee")
    await c.conta("loja ra", ".ra", "shopee")  # Shopee: a Cidade não importa
    await c.conta("loja desligada", ".sp", "shopee", ativo=False)
    await c.conta("amazon", ".sp", "amazon", integracao=False)
    d = await ler()
    assert {n: x["situacao"] for n, x in d.contas.items()} == {
        "ML igual": "Igual a hoje",
        "ML muda": "Muda",
        "ML sem tag": "Sem tag: não mexe",
        "ML fora da lista": "Fora da lista de contas do Flex",
        "ML sem integracao": "Sem integração",
        "ML dupla1": "Duas contas na mesma integração",
        "ML dupla2": "Duas contas na mesma integração",
        "ML sem flex": "Flex não contratado",
        "ML sem cidade": "Tag sem Cidade",
        "ML sem cidade 2": "Sem integração",
        "ML nao lida": "Cidade de saída não lida",
        "ML saltinho": f"Sai de Saltinho; a tag é de {SBC}",
        "Shopee loja": "Igual a hoje",
        "Shopee loja ra": "Muda",
        "Shopee loja desligada": "Entrega Direta desligada",
    }
    fora = "O robô move hoje e ficaria de fora: ML"
    assert d.avisos == [
        f"{fora} dupla1 (duas contas na mesma integração).",
        f"{fora} dupla2 (duas contas na mesma integração).",
        f"{fora} sem cidade (tag sem Cidade).",
        f"{fora} sem tag (sem tag).",
        f"{fora} arquivada (sem conta em Cadastros › Contas).",
        "Tag sem Cidade: .ci e .ra.",
    ]
    assert (await ler(plataforma="shopee")).avisos == []

    # Trocado o local único, o .sp da Shopee deixa de ser o de hoje.
    await db.execute(
        text("INSERT INTO flex_local (id, cidade, lote) VALUES (1, 'Piracicaba', 'pi')")
    )
    try:
        d = await ler()
    finally:
        await db.execute(text("DELETE FROM flex_local"))
        await db.commit()
    assert d.local == {"cidade": "Piracicaba", "tag": ".pi"}
    assert d.contas["Shopee loja"]["situacao"] == "Muda"


async def test_conta_movida_hoje_que_nenhuma_conta_do_cadastro_alcanca(c, db, ler):
    """Renomeada em Cadastros › Contas, a conta sem o id da integração se solta dela; o robô de hoje
    continua a mover os anúncios, e a vaga deles no limite por família continua tomada."""
    c.mp.setattr(get_settings(), "flex_max_anuncios_por_familia", 1)
    await c.produto("dg010.sp", 9)
    await c.conta("kia", ".sp", "shopee", fk=False)
    await c.conta("parada", ".sp", "shopee", fk=False, ativo=False)  # o robô não a move
    await c.conta("loja", ".sp", "shopee")
    await c.anuncio("kia", "100", "dg010.sp", flex=True)
    await c.anuncio("loja", "200", "dg010.sp", flex=False)
    await _rodar(c)
    d = await ler()
    assert (d.contas["Shopee kia"]["situacao"], d.avisos) == ("Igual a hoje", [])
    for nome in ("kia", "parada"):
        await db.execute(
            update(StoreInfo)
            .where(StoreInfo.account_name == nome)
            .values(account_name=f"{nome} nova")
        )
    d = await ler()
    aviso = "O robô move hoje e ficaria de fora: Shopee kia (sem conta em Cadastros › Contas)."
    assert (d.contas["Shopee kia nova"]["situacao"], d.avisos) == ("Sem integração", [aviso])
    assert d.contas["Shopee loja"]["diferente_de_hoje"] == 1
    assert (await ler(plataforma="shopee", conta=str(c.iid["kia"]))).avisos == [aviso]
    assert (await ler(plataforma="ml")).avisos == []
    assert (await ler(conta=str(c.iid["loja"]))).avisos == []


async def test_sem_leitura(c, db, ler):
    await c.produto("b001", 9, "Mala")
    await c.produto("b002", 0, "Mala")
    await c.conta("poofy", ".cd", origem="Saltinho")
    for sku in ("b001", "b002"):
        await c.anuncio("poofy", sku, sku)
    d = await ler()
    assert [d.contas["ML poofy"][k] for k in NUMEROS] == [2, 0, 2, 0, 0, 0]
    assert d.avisos == ["Sem leitura: 2 anúncios. Ligaria e Desligaria não contam esses."]
    assert (d.total, d.anuncios) == (0, [])

    await _leitura(c, "poofy", b002="ligado")
    d = await ler()
    assert [d.contas["ML poofy"][k] for k in NUMEROS] == [2, 1, 1, 0, 1, 1]
    assert d.avisos == ["Sem leitura: 1 anúncio. Ligaria e Desligaria não contam esse."]


async def test_diferente_de_hoje_e_contra_o_local_unico(c, db, ler):
    """Na loja que o robô já move: os anúncios que a tag nova decide de outro jeito."""
    for sku, stock in {
        "dg010.sp": 9, "dg010.pi": 9, "dg020.sp": 9, "dg020.pi": 0, "dg030.sp": 0, "dg030.pi": 9,
        "dg040.sp": 9, "dg040.ci": 9,
    }.items():  # fmt: skip
        await c.produto(sku, stock)
    await c.conta("loja", ".pi", "shopee")
    for i, (sku, flex) in enumerate(
        [("dg010.sp", True), ("dg020.sp", True), ("dg030.sp", False), ("dg040.ci", False)], 1
    ):
        await c.anuncio("loja", f"{i}00", sku, flex=flex)
    await _rodar(c)
    d = await ler()
    loja = d.contas["Shopee loja"]
    # 200 e 400 sairiam (400 já está desligado); 300 entraria.
    assert (loja["situacao"], loja["diferente_de_hoje"]) == ("Muda", 3)
    assert (loja["ligaria"], loja["desligaria"]) == (1, 1)
    assert [(x["anuncio"], x["hoje"], x["ficaria"]) for x in d.anuncios] == [
        ("200", "Ligado", "Desligado"),
        ("300", "Desligado", "Ligado"),
    ]


async def test_venda_no_meio_nao_vira_diferente_de_hoje(c, db, ler, monkeypatch):
    await c.produto("dg010.sp", 9)
    await c.conta("loja", ".sp", "shopee")
    await c.anuncio("loja", "100", "dg010.sp", flex=True)
    await _rodar(c)
    calcular = flex_tag_conta.calcular

    async def com_venda(session):
        contas = await calcular(session)
        await db.execute(update(Product).values(stock=0))
        await db.commit()
        return contas

    monkeypatch.setattr(flex_tag_conta, "calcular", com_venda)
    assert (await ler()).contas["Shopee loja"]["diferente_de_hoje"] == 0
    assert (await ler()).contas["Shopee loja"]["desligaria"] == 1


async def test_limite_por_familia_conta_a_conta_que_ficaria_de_fora(c, db, ler):
    """A vaga da família é hoje da conta sem tag: a outra ganharia, e isso é diferente de hoje."""
    c.mp.setattr(get_settings(), "flex_max_anuncios_por_familia", 1)
    await c.produto("dg010.sp", 9)
    await c.conta("de fora", None)
    await c.conta("fica", ".sp")
    await c.anuncio("de fora", "MLB1", "dg010.sp", flex=True)
    await c.anuncio("fica", "MLB2", "dg010.sp", flex=False)
    await _rodar(c)
    hoje = {
        e.external_id: e.desejado for e in (await db.execute(select(FlexAnuncioEstado))).scalars()
    }
    assert hoje == {"MLB1": "ligado", "MLB2": "desligado"}
    assert (await ler()).contas["ML fica"]["diferente_de_hoje"] == 1


# ---- Os anúncios ---------------------------------------------------------------------------------


async def test_anuncios_mala_no_cd_kit_e_a_variacao_com_menos(c, ler):
    for sku, stock, categoria in [
        ("b025.12", 84, "Mala"), ("b002.12", 5, "Mala"), ("b002.18", 2, "Mala"),
        ("dg010.sp", 9, "Celular"), ("dg010.pi", 24, "Celular"), ("dg020.ci", 9, "Celular"),
        ("dg020.pi", 5, "Celular"), ("dg010.ci+dg020.ci", 1, "Celular"),
        ("dg010.pi+dg020.pi", 5, "Celular"), ("dg030.pi", 0, "Celular"),
    ]:  # fmt: skip
        await c.produto(sku, stock, categoria)
    await c.produto("b002.12.18", 2, "Mala Kit", formato="E", de=("b002.12", "b002.18"))
    await c.conta("Poofy", ".cd", origem="Saltinho")
    await c.conta("pira", ".pi", origem="Piracicaba")
    for ext, skus, visto in [
        ("MLB1", ["b025.12"], "desligado"), ("MLB2", ["b002.12.18"], "ligado"),
        ("MLB3", ["dg010.sp"], "ligado"), ("MLB4", ["b025.12", "b002.12"], "desligado"),
        ("MLB5", ["b025.12"], "ligado"),
    ]:  # fmt: skip
        await c.anuncio("Poofy", ext, *skus)
        await _leitura(c, "Poofy", **{ext: visto})
    for ext, skus, visto in [
        ("MLB6", ["dg010.sp", "dg020.ci"], "desligado"), ("MLB7", ["dg010.ci+dg020.ci"], "ligado"),
        ("MLB8", ["dg010.ci+dg020.ci"], "desligado"), ("MLB9", ["dg030.pi"], "ligado"),
    ]:  # fmt: skip
        await c.anuncio("pira", ext, *skus)
        await _leitura(c, "pira", **{ext: visto})
    d = await ler()
    assert d.total == 6
    # A–Z por conta (sem olhar maiúsculas) e anúncio.
    assert [tuple(x.values()) for x in d.anuncios] == [
        (
            "ML", "pira", "MLB6", "dg020.ci", ".pi", 5, "Desligado", "Ligado",
            "5 peças livres em Piracicaba (dg020.pi) — dá para ter Flex (o mínimo é 3).",
        ),
        (
            "ML", "pira", "MLB8", "dg010.ci+dg020.ci", ".pi", 5, "Desligado", "Ligado",
            "5 peças livres em Piracicaba (dg010.pi+dg020.pi) — dá para ter Flex (o mínimo é 3).",
        ),
        (
            "ML", "pira", "MLB9", "dg030.pi", ".pi", 0, "Ligado", "Desligado",
            "Sem peça livre em Piracicaba (dg030.pi) — com menos de 1 o Flex fica desligado.",
        ),
        (
            "ML", "Poofy", "MLB1", "b025.12", ".cd", 84, "Desligado", "Ligado",
            "84 peças livres em Saltinho (b025.12) — dá para ter Flex (o mínimo é 3).",
        ),
        (
            "ML", "Poofy", "MLB3", "dg010.sp", ".cd", "—", "Ligado", "Desligado",
            "O produto dg010.cd não existe (ou está inativo) no DaVinci — sem saber quanto há em "
            "Saltinho, o Flex não liga.",
        ),
        (
            "ML", "Poofy", "MLB4", "b002.12", ".cd", 5, "Desligado", "Ligado",
            "5 peças livres em Saltinho (b002.12) — dá para ter Flex (o mínimo é 3).",
        ),
    ]  # fmt: skip


async def test_paginas_e_filtros(c, ler):
    await c.produto("b001", 9, "Mala")
    for conta, quantos in {"poofy": 501, "m1": 1}.items():
        await c.conta(conta, ".cd", origem="Saltinho")
        for i in range(quantos):
            await c.anuncio(conta, f"MLB{i:03}", "b001")
            await _leitura(c, conta, **{f"MLB{i:03}": "desligado"})
    await c.conta("loja", ".cd", "shopee")
    primeira, segunda = await ler(), await ler(pagina=2)
    assert primeira.total == segunda.total == 502
    assert [len(x.anuncios) for x in (primeira, segunda, await ler(pagina=3))] == [500, 2, 0]
    assert [x["anuncio"] for x in segunda.anuncios] == ["MLB499", "MLB500"]
    assert segunda.linhas == primeira.linhas

    d = await ler(conta=str(c.iid["m1"]))
    assert (list(d.contas), d.total) == (["ML m1"], 1)
    d = await ler(plataforma="shopee")
    assert (list(d.contas), d.total) == (["Shopee loja"], 0)
    assert (await ler(conta=str(c.iid["m1"]), plataforma="shopee")).linhas == []


@pytest.mark.parametrize(
    ("variacoes", "produto"),
    [
        # Quem barra é a variação sem vínculo: o código dela, ou nenhum.
        ((Variacao("dg070.pi"), Variacao("KIT Azul (2)", vinculo=VINCULO_SEM)), "KIT Azul (2)"),
        ((Variacao("dg070.pi"), Variacao(None, vinculo=VINCULO_SEM, ref="2")), None),
        ((Variacao("dg070.ci"), Variacao("dg070.pi", vinculo=VINCULO_MORTO)), "dg070.pi"),
        ((Variacao("dg070.ci"), Variacao("dg070.pi", ativo=False)), "dg070.pi"),
        ((Variacao("dg070.pi"), Variacao(None)), None),
        # Um código só, que a frase não cita.
        ((Variacao("dg070.ci", estoque_publicado=0),), "dg070.ci"),
        ((), None),
    ],
)  # fmt: skip
def test_produto_e_o_da_variacao_que_barra(variacoes, produto):
    a = Anuncio(uuid4(), "MLB1", "ml", variacoes)
    d = decidir(a, _SALDOS, ConfigFlex(), _PI)
    assert conf._produto(AnuncioTag(a, d, "desligar"), _PI) == produto


# ---- Desligaria por motivo -----------------------------------------------------------------------


_PI = TagDaConta(cidade="Piracicaba", lote="pi")
_SALDOS = {s: SaldoSp(s, n) for s, n in {"dg053.pi": 2, "dg060.pi": 0, "dg070.pi": 9}.items()}


def _com(sku, vinculo, ref=None):
    return Anuncio(
        uuid4(),
        "MLB1",
        "ml",
        (Variacao("dg070.ci"), Variacao(sku, vinculo=vinculo, ref=ref)),
    )


@pytest.mark.parametrize(
    ("anuncio", "frase", "motivo"),
    [
        (_an("dg060.ci"), "abaixo de", "falta_de_saldo"),
        (_an("dg053.ci"), "para ligar", "falta_de_saldo"),
        (_an("dg053.ci", observado="ligado"), "ligado fora do DaVinci", "falta_de_saldo"),
        (replace(_an(), conhecido=False), "fora do DaVinci", "sem_vinculo"),
        (_an(), "sem vínculo vivo", "sem_vinculo"),
        (_com("x777.ci", VINCULO_MORTO), "vínculo morto", "sem_vinculo"),
        (_com(None, VINCULO_SEM, "33"), "sem vínculo com produto", "sem_vinculo"),
        (_an(None), "variação sem produto", "sem_vinculo"),
        (_an("dg099.ci"), "dg099.pi não existe ativo", "sem_produto_na_tag"),
        (_an("b009"), "sem lote de venda", "sem_produto_na_tag"),
        (
            _an("dg070.ci", "dg099.ci", estoques=[5, 0]),
            "parada sem .pi (dg099.pi não existe ativo)",
            "sem_produto_na_tag",
        ),
        (replace(_an("dg070.ci"), status="paused"), "pausado", "outros"),
        (_an("dg070.ci", estoques=[0]), "nenhuma variação", "outros"),
        (_an("dg070.ci", ativo=False), "inativo ou excluído", "sem_produto_na_tag"),
        (_an("dg070.ci+dg070.ci"), "kits fora do Flex", "outros"),
        (_an("dg070.ci", recusa="403 item down"), "recusou ligar", "outros"),
        (
            replace(_an("dg070.ci"), bloqueio=flex_motor.MOTIVO_SEM_TAG_EM_USO),
            "conta sem tag de envio em uso",
            "outros",
        ),
    ],
)
def test_cada_frase_do_motor_tem_o_seu_motivo(anuncio, frase, motivo):
    d = decidir(anuncio, _SALDOS, ConfigFlex(), _PI)
    assert frase in d.motivo and d.desejado != "ligado"
    assert flex_tag_conta.por_que_desligaria(d) == motivo


def test_limite_por_familia_e_outros():
    cfg = ConfigFlex(max_anuncios_por_familia=1)
    anuncios = [_an("dg070.ci", ext=e) for e in ("MLB1", "MLB2")]
    d = decidir_lote(anuncios, _SALDOS, cfg, _PI)[anuncios[1].chave]
    assert d.motivo.startswith("limite de 1") and flex_tag_conta.por_que_desligaria(d) == "outros"


def test_kit_sem_a_composicao_e_outros():
    kit = frozenset({"b002.12.18"})
    cd = TagDaConta(cidade="Saltinho", lote="cd", sem_tag=kit, sem_composicao=kit)
    d = decidir(_an(*kit), {s: SaldoSp(s, 9) for s in kit}, ConfigFlex(), cd)
    assert d.motivo == "b002.12.18: kit sem a composição"
    assert flex_tag_conta.por_que_desligaria(d) == "outros"


# ---- O Excel -------------------------------------------------------------------------------------


async def _excel(client, **filtros):
    r = await client.get(ROTA, params={"formato": "xlsx", **filtros})
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    return {aba.title: list(aba.iter_rows(values_only=True)) for aba in wb}, wb, r


async def test_excel(c, client, ler, monkeypatch):
    monkeypatch.setattr(rota, "hoje", lambda: date(2026, 12, 3))
    monkeypatch.setattr(conf, "POR_PAGINA", 1)  # o Excel não tem página
    await c.produto("dg010.sp", 9)
    await c.produto("dg020.sp", 0)
    await c.conta("loja", ".sp", "shopee")
    await c.conta("=loja 2", ".sp", "shopee")
    await c.conta("vortan", None, "shopee")
    for conta in ("loja", "=loja 2", "vortan"):
        await c.anuncio(conta, "58202772455", "dg010.sp", flex=False)
        await c.anuncio(conta, "58202772456", "dg020.sp", flex=True)
    await _rodar(c)
    assert len((await ler()).anuncios) == 1
    abas, wb, r = await _excel(client)
    assert "conferencia-flex-2026-12-03.xlsx" in r.headers["content-disposition"]
    assert list(abas) == ["Contas", "Anúncios"]
    nada = "—" * 3  # Tag em uso, Desde e Espera liberação
    assert abas["Contas"] == [
        (
            "Plataforma", "Conta", "Tag", "Cidade da tag", "Cidade de saída", "Anúncios",
            "Ligados hoje", "Sem leitura", "Ligaria", "Desligaria", "Diferente de hoje", "Situação",
            "Tag em uso", "Desde", "Espera liberação", "Desligaria: falta de saldo",
            "Desligaria: sem vínculo", "Desligaria: sem produto na tag", "Desligaria: outros",
        ),
        ("Shopee", "=loja 2", ".sp", "—", "—", 2, 1, 0, 1, 1, 0, "Igual a hoje", *nada, 1, 0, 0, 0),
        ("Shopee", "loja", ".sp", "—", "—", 2, 1, 0, 1, 1, 0, "Igual a hoje", *nada, 1, 0, 0, 0),
        ("Shopee", "vortan", "—", "—", "—", 2, 1, *"—" * 4, "Sem tag: não mexe", *nada, *"—" * 4),
        ("Total", "—", "—", "—", "—", 6, 3, 0, 2, 2, 0, "—", *nada, 2, 0, 0, 0),
    ]  # fmt: skip
    assert abas["Anúncios"][0] == (
        "Plataforma", "Conta", "Anúncio", "Produto", "Tag", "Menor saldo", "Hoje", "Ficaria",
        "Motivo",
    )  # fmt: skip
    assert len(abas["Anúncios"]) == 5
    assert abas["Anúncios"][1][:8] == (
        "Shopee", "=loja 2", "58202772455", "dg010.sp", ".sp", 9, "Desligado", "Ligado",
    )  # fmt: skip
    assert {wb["Anúncios"][celula].data_type for celula in ("B2", "C2")} == {"s"}

    abas, *_ = await _excel(client, conta=str(c.iid["loja"]))
    assert [len(x) for x in abas.values()] == [3, 3]
    abas, *_ = await _excel(client, plataforma="ml")
    assert [len(x) for x in abas.values()] == [1, 1]


# ---- Sem tabela, sem tag, chave desligada; nada gravado ------------------------------------------


@pytest.mark.parametrize("chave", ["desligado", "observar", "ativo"])
async def test_qualquer_modo_da_chave_e_do_flex(c, ler, chave):
    c.mp.setattr(get_settings(), "flex_tag_por_conta", chave)
    c.mp.setattr(get_settings(), "flex_modo", "desligado")
    await c.produto("dg010.sp", 9)
    await c.conta("loja", ".pi", "shopee")
    await c.anuncio("loja", "100", "dg010.sp")
    d = await ler()
    assert (d.chave, d.modo, d.ultima_rodada) == (chave, "desligado", "—")
    assert (d.contas["Shopee loja"]["situacao"], d.contas["Shopee loja"]["anuncios"]) == ("Muda", 1)


async def test_sem_conta_e_sem_tag_nenhuma(c, client, ler):
    d = await ler()
    assert (d.linhas, d.avisos, d.total, d.ultima_rodada) == ([], [], 0, "—")
    await c.produto("dg010.sp", 9)
    await c.conta("loja", None, "shopee")
    await c.conta("saltinho", None, origem="Saltinho")
    await c.anuncio("loja", "100", "dg010.sp", flex=True)
    await _rodar(c)
    d = await ler()
    assert [[x[k] for k in NUMEROS] for x in d.linhas] == [["—"] * 6, [1, 1, *"—" * 4]]
    assert {x["situacao"] for x in d.linhas} == {"Sem tag: não mexe"}


TABELAS = ("store_info_flex", "produto_tag_cidades", "flex_tag_conta", "flex_tag_leitura")


@pytest.mark.parametrize("fora", [*((t,) for t in TABELAS), TABELAS])
async def test_sem_tabela(c, db, client, ler, fora):
    await c.produto("dg010.sp", 9)
    await c.conta("atlas", ".sp")
    await c.conta("poofy", ".cd", origem="Saltinho")
    await c.anuncio("atlas", "MLB1", "dg010.sp", flex=False)
    await _rodar(c)
    schema = Base.metadata.schema
    for t in fora:
        await db.execute(text(f'ALTER TABLE "{schema}".{t} RENAME TO {t}_fora'))
    try:
        d = await ler()
        abas, *_ = await _excel(client)
    finally:
        await db.rollback()
        for t in fora:
            await db.execute(text(f'ALTER TABLE "{schema}".{t}_fora RENAME TO {t}'))
        await db.commit()
    assert d.ultima_rodada == "—"
    assert d.contas["ML atlas"]["anuncios"] == 1 and len(abas["Contas"]) == 4
    assert d.contas["ML atlas"]["situacao"] == {
        "store_info_flex": "Sem tag: não mexe",
        "produto_tag_cidades": "Tag sem Cidade",
    }.get(fora[0], "Igual a hoje")


async def test_nada_gravado(c, db, client, ler, monkeypatch):
    await m365._exemplo(c)
    await _rodar(c)
    await flex_tag_conta.observar()
    c.ml.chamadas.clear()
    c.shopee.chamadas.clear()
    antes = await m365._foto(db)
    assert (await ler()).total
    await _excel(client)
    assert await m365._foto(db) == antes
    assert (c.ml.chamadas, c.shopee.chamadas) == ([], [])

    # E o banco recusaria: a transação da rota é somente-leitura.
    async def gravar(session, **_k):
        await session.execute(text("DELETE FROM flex_tag_conta"))

    monkeypatch.setattr(conf, "conferir", gravar)
    with pytest.raises(DBAPIError, match="read-only"):
        await client.get(ROTA)
