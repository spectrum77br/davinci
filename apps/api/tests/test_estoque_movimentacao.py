"""M-253 (02/12/2026): Estoque › aba Movimentação, o servidor do DaVinci.

GET /api/estoque/movimentacao (a lista), /movimentacao/entradas e /movimentacao/saidas (o detalhe
de um produto). O ERP é o de verdade (erp_local.api.create_app numa base SQLite temporária),
ligado por httpx.ASGITransport no lugar da rede interna, com os cabeçalhos e a lista de endereços
da produção (ERP_TRUST_PROXY=1, ERP_ALLOWED_HOSTS=erp). Nada chama o Bling.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local import bling_mirror
from app.erp_local import movement_report as relatorio
from app.erp_local.api import create_app
from app.models import (
    BlingOrder,
    CentroCusto,
    Company,
    EstoqueTransferencia,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    Store,
    UserRole,
)
from app.models.enums import Marketplace, StoreStatus
from app.models.produto_cadastro import (
    CHAVE_CONDICAO,
    CHAVE_COR,
    CHAVE_MODELO,
    CHAVE_TAG_ENVIO,
)
from app.models.stock_check import StockCheck
from app.services import estoque_movimentacao as svc

BRT = ZoneInfo("America/Sao_Paulo")
DIA = "2026-12-01"
VER = {"controle_estoque": {"view": True, "edit": True, "delete": False}}
# 17/12/2026: os simples do cenário do ERP (demo.seed) não estão na cópia; a lista do
# administrador os mostra depois dos da cópia (test_movimentacao_so_no_erp_1712.py).
SO_NO_ERP = ("demo.aparelho", "demo.fone")
CAMPOS = {
    "sku",
    "numero",
    "tag_envio",
    "nome",
    "produto_modelo",
    "cor",
    "produto_modelo_fabricante",  # M-643
    "condicao",
    "categoria",
    "centro_custo",  # M-626
    "situacao",
    "tag",
    "descricao",
    "titulo_limpo",  # M-639: só para a busca da tela
    "entrada",
    "saida",
    "saldo",
    "reserva",
    "pedidos_enviados",  # M-380
    "pedidos_conferidos",  # M-381
    "conferido",
    "conferido_por",
    "conferido_em",
    # M-872: o que a Conferência já pagou dos pedidos conferidos do código.
    "financeiro",
    "financeiro_datas",
    "financeiro_pagos",
}


def brasilia(dia: str, hora: int, minuto: int = 0) -> datetime:
    return datetime.fromisoformat(f"{dia}T{hora:02d}:{minuto:02d}:00").replace(tzinfo=BRT)


def lancar(erp, sku, fisico, quando, reservado=0, motivo=bling_mirror.REASON) -> int:
    """Um lançamento do ERP como o espelho grava (created_at em UTC)."""
    with erp.connection() as db:
        db.execute(
            "INSERT INTO movements(operation_key,sku,depot,physical_delta,reserved_delta,reason,"
            "created_at) VALUES (NULL,?,'geral',?,?,?,?)",
            (sku, str(fisico), str(reservado), motivo, quando.astimezone(UTC).isoformat()),
        )
        db.commit()
        return db.execute("SELECT max(id) FROM movements").fetchone()[0]


def ligar(erp, mov, numero, qtd, origem, hora=None, nota=None, quem=None) -> None:
    """Uma ligação do espelho (venda, transferência ou manual) como bling_mirror grava."""
    with erp.connection() as db:
        db.executescript(bling_mirror.SCHEMA)
        db.execute(
            "INSERT INTO movement_orders(movement_id,number,quantity,source,shipped_at,note,who)"
            " VALUES (?,?,?,?,?,?,?)",
            (
                mov,
                numero,
                str(qtd),
                origem,
                hora.astimezone(UTC).isoformat() if hora else None,
                nota,
                quem,
            ),
        )
        db.commit()


def _host_do_erp() -> str:
    from urllib.parse import urlsplit

    from app.config import get_settings

    return urlsplit(get_settings().erp_interno_url).hostname or ""


@pytest.fixture
def erp(tmp_path, monkeypatch):
    """O ERP de verdade, atrás do portão como na produção."""
    monkeypatch.setenv("ERP_ALLOWED_HOSTS", _host_do_erp())
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    app = create_app(tmp_path / "erp.sqlite3")
    base = app.state.erp
    base.command("seed", "demo.seed", {})
    for sku, nome, tipo in (
        ("a001.ci", "Fone Bluetooth A001 - Preto", "simple"),
        ("a001.pi", "Fone Bluetooth A001 - Preto", "simple"),
        ("a002.pi", "Fone A002", "simple"),
        ("z2825", "Uranyx A17 Pro Max 8.256 - Preto AVULSO SALVADO", "simple"),
        ("frete.ci", "Frete", "service"),
    ):
        base.command("criar-" + sku, "product.create", {"sku": sku, "name": nome, "kind": tipo})
    with base.connection() as db:
        db.execute("INSERT INTO own_categories VALUES ('c1',NULL,'Fones','active',1,'{}','x')")
        db.execute("INSERT INTO own_product_categories VALUES ('a001.ci','c1',1,'x')")
        db.execute(
            "INSERT INTO product_details VALUES ('a002.pi',1,?,'x')",
            (json.dumps({"status": "inactive"}),),
        )
        db.commit()
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.ASGITransport(app=app))
    return base


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    admin = await make_user(role=UserRole.ADMIN, permissions=VER)
    admin.name = "harry potter"
    tipo = {
        c: ProdutoCadastroTipo(nome=n, chave=c)
        for c, n in (
            (CHAVE_TAG_ENVIO, "Tag de envio"),
            (CHAVE_COR, "Cor"),
            (CHAVE_CONDICAO, "Condição"),
            (CHAVE_MODELO, "Modelo"),
        )
    }
    centro = CentroCusto(nome="Celular")
    db.add_all([*tipo.values(), centro])
    await db.flush()
    db.add_all(
        ProdutoCadastro(tipo_id=tipo[CHAVE_TAG_ENVIO].id, nome=t)
        for t in (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
    )
    preto = ProdutoCadastro(tipo_id=tipo[CHAVE_COR].id, nome="Preto")
    salvado = ProdutoCadastro(tipo_id=tipo[CHAVE_CONDICAO].id, nome="Salvado")
    modelo = ProdutoCadastro(tipo_id=tipo[CHAVE_MODELO].id, nome="A17", centro_custo_id=centro.id)
    db.add_all([preto, salvado, modelo])
    await db.flush()
    db.add_all(
        [
            ProdutoRegra(sku_base="a001", cor_id=preto.id),
            ProdutoRegra(sku_base="z2825", cor_id=preto.id, produto_modelo_id=modelo.id),
            ProdutoRegraCondicao(sku_base="z2825", condicao_id=salvado.id),
        ]
    )
    for sku, nome, estoque, reserva, situacao, formato in (
        ("a001.ci", "Fone A001 (DaVinci)", 422, 1, "A", "S"),
        ("a001.pi", "Fone A001 (DaVinci)", 5, 0, "A", "S"),
        ("a002.pi", "Fone A002", 0, 0, "A", "S"),
        ("z2825", "Uranyx A17", 1, 0, None, None),
        ("frete.ci", "Frete", 0, 0, "A", "S"),
        ("b009.pi", "Só no DaVinci", 2, -1, "A", "S"),
        ("x001.ci", "Inativo", 9, 0, "I", "S"),
        ("k001.ci", "Kit sem mais", 9, 0, "A", "E"),
        ("dg001.pi+a001.pi", "Kit", 9, 0, "A", "S"),
        ("7", "Caixa", 9, 0, "A", "S"),
    ):
        db.add(
            Product(
                user_id=admin.id,
                sku=sku,
                name=nome,
                stock=estoque,
                reserved_stock=reserva,
                min_stock=0,
                situacao=situacao,
                formato=formato,
            )
        )
    await db.commit()
    return SimpleNamespace(admin=admin)


async def _pegar(client, rota, **params):
    return await client.get(f"/api/estoque/movimentacao{rota}", params=params)


# --------------------------------------------------------------- lista


@pytest.mark.asyncio
async def test_lista_campos_somas_saldo_e_conferido(db, client, auth_as, erp, cena):
    lancar(erp, "a001.ci", 500, brasilia(DIA, 7), motivo=relatorio.OPENING)  # abertura: fora
    lancar(erp, "a001.ci", 0, brasilia(DIA, 8), reservado=1)  # só reserva: fora
    lancar(erp, "a001.ci", -3, brasilia(DIA, 10))
    lancar(erp, "a001.ci", 12, brasilia(DIA, 23, 30))  # 02:30 UTC do dia seguinte: conta no dia
    lancar(erp, "a001.ci", -5, brasilia("2026-12-02", 0, 5))  # dia seguinte: fora
    lancar(erp, "frete.ci", -1, brasilia(DIA, 10))
    outro = await _usuario(db, "cairo sa", UserRole.USER)
    db.add_all(
        [
            StockCheck(
                user_id=outro.id,
                section="estoque",
                reference_id="a001.ci",
                reference_date=date(2026, 11, 30),
                conferido=True,
                updated_at=datetime(2026, 11, 30, 15, tzinfo=UTC),
            ),
            StockCheck(
                user_id=cena.admin.id,
                section="estoque",
                reference_id="a001.ci",
                reference_date=date(2026, 12, 1),
                conferido=True,
                updated_at=datetime(2026, 12, 1, 13, tzinfo=UTC),
            ),
            StockCheck(
                user_id=outro.id,
                section="estoque",
                reference_id="a001.pi",
                reference_date=date(2026, 12, 1),
                conferido=False,
            ),
        ]
    )
    await db.commit()
    auth_as(cena.admin)
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["periodo"] == {"de": DIA, "ate": DIA}
    # M-379: as tags de Cadastros › Tag de envio, A–Z (administrador: todas).
    assert corpo["tags_envio"] == [".cd", ".ci", ".pi", ".ra", ".sa", ".sp"]
    linhas = {x["sku"]: x for x in corpo["data"]}
    # Simples ativos do Controle de Estoque, menos o serviço do ERP; mesmo sem movimento. Depois
    # deles (17/12/2026), os que só o ERP tem: os dois simples do cenário do ERP (demo.seed).
    assert [x["sku"] for x in corpo["data"]] == [
        "a001.ci",
        "a001.pi",
        "a002.pi",
        "b009.pi",
        "z2825",
        *SO_NO_ERP,
    ]
    assert all(set(x) == CAMPOS for x in corpo["data"])
    a001 = dict(linhas["a001.ci"])
    assert a001.pop("conferido_em") == "2026-12-01T10:00:00-03:00"
    # M-626: o Centro de custo (texto ou null) é conferido em test_m515_descricao_da_mala_na_lista.
    centro_a001 = a001.pop("centro_custo")
    assert centro_a001 is None or isinstance(centro_a001, str)
    assert a001 == {
        "sku": "a001.ci",
        "numero": "a001",
        "tag_envio": ".ci",
        "nome": "Fone Bluetooth A001 - Preto",
        "produto_modelo": None,
        "cor": "Preto",
        "produto_modelo_fabricante": "",  # M-643: vazio = ""
        "condicao": None,
        "categoria": "Fones",
        "situacao": "Ativo",
        "tag": ".ci",
        # M-639: a Descrição é o nome gravado; o título limpo de antes vai à parte (busca).
        "descricao": "Fone Bluetooth A001 - Preto",
        "titulo_limpo": "Fone Bluetooth A001",
        "entrada": 12,
        "saida": 3,
        "saldo": 423,
        "reserva": 1,
        "pedidos_enviados": [],  # saídas sem pedido ligado
        "pedidos_conferidos": [],
        "conferido": True,
        "conferido_por": "harry potter",
        # M-872: nada pago pela Conferência.
        "financeiro": None,
        "financeiro_datas": [],
        "financeiro_pagos": 0,
    }
    # Conferido false não é marca; sem movimento: 0, nunca null.
    assert linhas["a001.pi"]["conferido"] is False and linhas["a001.pi"]["conferido_por"] is None
    assert (linhas["a001.pi"]["entrada"], linhas["a001.pi"]["saida"]) == (0, 0)
    assert linhas["a002.pi"]["situacao"] == "Inativo" and linhas["a002.pi"]["categoria"] is None
    # Fora do ERP: o nome do DaVinci; a reserva negativa como o Controle de Estoque mostra.
    b009 = linhas["b009.pi"]
    assert (b009["nome"], b009["descricao"], b009["situacao"], b009["categoria"]) == (
        "Só no DaVinci",
        "Só no DaVinci",
        "Ativo",
        None,
    )
    assert (b009["saldo"], b009["reserva"], b009["tag"], b009["cor"]) == (1, -1, ".pi", None)
    z = linhas["z2825"]
    assert (z["tag"], z["produto_modelo"], z["cor"]) == (None, "A17", "Preto")
    # M-379: a Condição do cadastro; celular sem tag no código: só no Total.
    assert (z["condicao"], z["numero"], z["tag_envio"]) == ("Salvado", "z2825", None)
    assert (b009["numero"], b009["tag_envio"], b009["condicao"]) == ("b009", ".pi", None)
    # M-639: a Descrição é o nome como está gravado (com a cor, o AVULSO e o SALVADO).
    assert z["descricao"] == z["nome"] == "Uranyx A17 Pro Max 8.256 - Preto AVULSO SALVADO"
    # O título limpo de antes, para a busca: sem a Condição, a cor e o AVULSO (M-462) saem; o
    # SALVADO fica.
    assert z["titulo_limpo"] == "Uranyx A17 Pro Max 8.256 SALVADO"
    # Vários dias: a saída do dia 2 entra; a marca de 30/11 de outra pessoa não é a mais nova.
    r = await _pegar(client, "", de="2026-11-30", ate="2026-12-02")
    a001 = next(x for x in r.json()["data"] if x["sku"] == "a001.ci")
    assert (a001["entrada"], a001["saida"], a001["conferido_por"]) == (12, 8, "harry potter")
    # Rodar 2x: o mesmo.
    assert (await _pegar(client, "", de="2026-11-30", ate="2026-12-02")).json() == r.json()


async def _usuario(db, nome, papel, tags=None, perms=VER):
    from app.models import User, UserStatus

    email = f"m253-{uuid.uuid4().hex[:8]}@davinci-test.com"
    u = User(
        open_id=f"email:{email}",
        email=email,
        name=nome,
        role=papel,
        status=UserStatus.ACTIVE,
        permissions=perms,
        stock_tags=tags,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "de,ate",
    [
        ("", DIA),
        (DIA, ""),
        (None, None),
        ("2026-02-30", DIA),
        ("2026-12-02", DIA),
        ("01/12/2026", DIA),
        ("2026-12-1", DIA),
    ],
)
async def test_periodo_invalido(client, auth_as, erp, cena, de, ate):
    auth_as(cena.admin)
    params = {k: v for k, v in (("de", de), ("ate", ate)) if v is not None}
    for rota in ("", "/entradas", "/saidas"):
        r = await client.get(
            f"/api/estoque/movimentacao{rota}", params={**params, "sku": "a001.ci"}
        )
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == {"code": "periodo", "message": "Período inválido."}


# --------------------------------------------------------------- M-379: número, tag e Condição

CASOS_NUMERO = json.loads(
    (Path(__file__).resolve().parents[1] / "erp_local_tests" / "numero_casos.json").read_text(
        encoding="utf-8"
    )
)


def _como_tags_de_envio(tags):
    """A lista como services/sku_tag_envio.tags_de_envio devolve (sem espaços, minúsculas, sem
    as vazias, a mais longa primeiro)."""
    limpas = {str(t).strip().lower() for t in tags}
    return sorted((t for t in limpas if t), key=lambda t: (-len(t), t))


def test_numero_da_lista_com_os_casos_da_tela():
    for grupo in CASOS_NUMERO:
        tags = _como_tags_de_envio(grupo["tags"])
        for sku, esperado in grupo["casos"]:
            assert svc.numero_do_codigo(sku, tags) == esperado, (sku, grupo["tags"])


TAGS_M379 = _como_tags_de_envio([".cd", ".ci", ".dv", ".pi", ".ra", ".sp"])


@pytest.mark.parametrize(
    "sku,categoria,esperado",
    [
        ("a001.cd", "Fones", (".cd", True)),
        ("a001.sp", None, (".sp", True)),
        ("A001.SP", "", (".sp", True)),
        ("a006", "Malas de Viagem", (".cd", False)),
        ("a006", "  mala grande", (".cd", False)),
        ("e001", "Eletroportáteis", (".cd", False)),
        ("c001", "Celulares", (None, False)),
        ("c001", None, (None, False)),
        ("z2827.us", "Celulares", (None, False)),
        ("z2827.us", "Malas de Viagem", (None, False)),
        ("m004.sp", "Malas de Viagem", (".sp", True)),
        ("dg054.ci+a003.ci", "", (".ci", True)),
        ("dg054.ci+a003.sp", "", (None, False)),
        ("dg054.ci+a003", "Malas de Viagem", (None, False)),
    ],
)
def test_tag_do_codigo_igual_a_aba_produtos(sku, categoria, esperado):
    assert svc.tag_do_codigo(sku, categoria, TAGS_M379) == esperado


def test_tag_padrao_so_com_o_cd_no_cadastro():
    sem_cd = [t for t in TAGS_M379 if t != ".cd"]
    assert svc.tag_do_codigo("a006", "Malas de Viagem", sem_cd) == (None, False)


def test_dois_codigos_na_mesma_tag():
    # Fica o que traz a tag escrita, mesmo depois na lista; empate: o 1º; o outro, só no Total.
    assert svc.tags_no_numero([("m1", ".cd", False), ("m1", ".cd", True)]) == [None, ".cd"]
    assert svc.tags_no_numero([("m1", ".cd", True), ("m1", ".cd", False)]) == [".cd", None]
    assert svc.tags_no_numero([("m1", ".cd", False), ("m1", ".cd", False)]) == [".cd", None]
    assert svc.tags_no_numero([("a1", ".sp", True), ("a1", ".sp", True)]) == [".sp", None]
    # Outro número ou outra tag: cada um no seu lugar; None fica None.
    assert svc.tags_no_numero(
        [("a1", ".sp", True), ("a1", ".ci", True), ("a2", ".sp", True), ("a1", None, False)]
    ) == [".sp", ".ci", ".sp", None]


async def _cena_m379(db, erp, cena):
    """Códigos com cada tag, maiúsculas, mala, eletro e celular, e duas Condições no m001."""
    from sqlalchemy import select

    no_erp = (
        ("m001", "c2"),
        ("m002", "c2"),
        ("m003.us", "c2"),
        ("m004.sp", "c2"),
        ("e001", "c3"),
        ("c001", "c4"),
        ("c002.us", "c4"),
    )
    for sku, _ in no_erp:
        erp.command("criar-" + sku, "product.create", {"sku": sku, "name": "P " + sku})
    with erp.connection() as banco:
        for versao, (cid, nome) in enumerate(
            (("c2", "Malas de Viagem"), ("c3", "Eletroportáteis"), ("c4", "Celulares")), start=2
        ):
            banco.execute(
                "INSERT INTO own_categories VALUES (?,NULL,?,'active',?,'{}','x')",
                (cid, nome, versao),
            )
        for sku, cid in no_erp:
            banco.execute("INSERT INTO own_product_categories VALUES (?,?,1,'x')", (sku, cid))
        banco.commit()
    for sku in (
        *(s for s, _ in no_erp),
        "a001.cd",
        "a001.ra",
        "a001.sp",
        "A003.SP",
        "m001.cd",
    ):
        db.add(
            Product(
                user_id=cena.admin.id,
                sku=sku,
                name="P " + sku,
                stock=1,
                reserved_stock=0,
                min_stock=0,
                situacao="A",
                formato="S",
            )
        )
    salvado = (
        await db.execute(select(ProdutoCadastro).where(ProdutoCadastro.nome == "Salvado"))
    ).scalar_one()
    avulso = ProdutoCadastro(tipo_id=salvado.tipo_id, nome="Avulso")
    sa = (
        await db.execute(select(ProdutoCadastro).where(ProdutoCadastro.nome == ".sa"))
    ).scalar_one()
    db.add(avulso)
    await db.flush()
    db.add_all(
        [
            ProdutoRegra(sku_base="m001"),
            ProdutoRegra(sku_base="c002.us", tag_envio_id=sa.id),  # M-463
            ProdutoRegraCondicao(sku_base="m001", condicao_id=salvado.id),
            ProdutoRegraCondicao(sku_base="m001", condicao_id=avulso.id),
        ]
    )
    await db.commit()


@pytest.mark.asyncio
async def test_numero_tag_de_envio_e_condicao_por_codigo(db, client, auth_as, erp, cena):
    await _cena_m379(db, erp, cena)
    auth_as(cena.admin)
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["tags_envio"] == [".cd", ".ci", ".pi", ".ra", ".sa", ".sp"]
    linhas = {x["sku"]: x for x in corpo["data"]}
    assert all(set(x) == CAMPOS for x in corpo["data"])
    vistos = {sku: (x["numero"], x["tag_envio"]) for sku, x in linhas.items()}
    assert vistos == {
        # Cada tag no código: o mesmo número, cada um na sua tag.
        "a001.cd": ("a001", ".cd"),
        "a001.ci": ("a001", ".ci"),
        "a001.pi": ("a001", ".pi"),
        "a001.ra": ("a001", ".ra"),
        "a001.sp": ("a001", ".sp"),
        "a002.pi": ("a002", ".pi"),
        # Maiúsculas: o número em minúsculas.
        "A003.SP": ("a003", ".sp"),
        "b009.pi": ("b009", ".pi"),
        # Mala sem tag e com o .cd escrito no mesmo número: fica o escrito; o outro, só no Total.
        "m001": ("m001", None),
        "m001.cd": ("m001", ".cd"),
        # Mala e eletro sem tag: .cd; celular sem tag: só no Total.
        "m002": ("m002", ".cd"),
        "e001": ("e001", ".cd"),
        "c001": ("c001", None),
        "z2825": ("z2825", None),
        # Fim fora do cadastro (.us): inteiro e só no Total; com a Tag de envio (M-463), na dela.
        "c002.us": ("c002.us", ".sa"),
        "m003.us": ("m003.us", None),
        "m004.sp": ("m004", ".sp"),
        # 17/12/2026: só no ERP (o cenário dele), sem tag no código: só no Total.
        **{sku: (sku, None) for sku in SO_NO_ERP},
    }
    # Duas Condições: A–Z com vírgula; sem Condição: null. A coluna Tag não sai da Condição (M-463).
    assert linhas["m001"]["condicao"] == linhas["m001.cd"]["condicao"] == "Avulso, Salvado"
    assert linhas["m001"]["tag"] is None and linhas["m001.cd"]["tag"] == ".cd"
    assert linhas["c002.us"]["tag"] == ".sa"
    assert linhas["z2825"]["condicao"] == "Salvado"
    assert linhas["m002"]["condicao"] is None and linhas["a001.cd"]["condicao"] is None
    assert linhas["m002"]["categoria"] == "Malas de Viagem"


@pytest.mark.asyncio
async def test_cadastros_nao_lidos(client, auth_as, erp, cena, monkeypatch):
    async def falha(_session, _skus):
        raise RuntimeError("cadastro fora")

    monkeypatch.setattr(svc, "_cadastros", falha)
    auth_as(cena.admin)
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["tags_envio"] == []
    assert [(x["sku"], x["numero"], x["tag_envio"], x["condicao"]) for x in corpo["data"]] == [
        ("a001.ci", "a001.ci", None, None),
        ("a001.pi", "a001.pi", None, None),
        ("a002.pi", "a002.pi", None, None),
        ("b009.pi", "b009.pi", None, None),
        ("z2825", "z2825", None, None),
        *((sku, sku, None, None) for sku in SO_NO_ERP),  # 17/12/2026: só no ERP
    ]
    z = next(x for x in corpo["data"] if x["sku"] == "z2825")
    # M-639: sem o cadastro, a Descrição continua o nome gravado; M-462: o título limpo da busca
    # é o nome só sem o AVULSO.
    assert z["descricao"] == "Uranyx A17 Pro Max 8.256 - Preto AVULSO SALVADO"
    assert z["titulo_limpo"] == "Uranyx A17 Pro Max 8.256 - Preto SALVADO"


@pytest.mark.asyncio
async def test_usuario_de_uma_tag_recebe_so_as_suas(db, client, auth_as, erp, cena, monkeypatch):
    monkeypatch.setattr(svc, "SO_ADMINISTRADOR", False)
    await _cena_m379(db, erp, cena)
    pi = await _usuario(db, "operador pi", UserRole.USER, tags=["pi"])
    auth_as(pi)
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["tags_envio"] == [".pi"]
    assert {x["tag_envio"] for x in corpo["data"]} == {".pi"}


# --------------------------------------------------------------- acesso e cerca por tag


@pytest.mark.asyncio
async def test_so_administrador_ate_o_ok_do_acesso(db, client, auth_as, erp, cena, monkeypatch):
    # A chave foi ligada (M-258, 03/12); desligada de novo, volta a ser só do administrador.
    monkeypatch.setattr(svc, "SO_ADMINISTRADOR", True)
    com_tag = await _usuario(db, "pi", UserRole.USER, tags=["pi"])
    sem_permissao = await _usuario(db, "x", UserRole.USER, tags=["pi"], perms={})
    for rota in ("", "/entradas", "/saidas"):
        auth_as(com_tag)
        r = await _pegar(client, rota, sku="a001.pi", de=DIA, ate=DIA)
        assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"})
        auth_as(sem_permissao)
        r = await _pegar(client, rota, sku="a001.pi", de=DIA, ate=DIA)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "forbidden"


@pytest.mark.asyncio
async def test_cerca_por_tag_quando_o_acesso_abrir(db, client, auth_as, erp, cena, monkeypatch):
    monkeypatch.setattr(svc, "SO_ADMINISTRADOR", False)
    lancar(erp, "a001.pi", -2, brasilia(DIA, 10))
    pi = await _usuario(db, "operador pi", UserRole.USER, tags=["pi"])
    sem_tag = await _usuario(db, "sem tag", UserRole.USER, tags=[])
    db.add(
        StockCheck(
            user_id=cena.admin.id,
            section="estoque",
            reference_id="a001.pi",
            reference_date=date(2026, 12, 1),
            conferido=True,
        )
    )
    await db.commit()
    auth_as(pi)
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    assert [x["sku"] for x in r.json()["data"]] == ["a001.pi", "a002.pi", "b009.pi"]
    # M-379: quem só vê algumas tags recebe só as tag_envio das suas linhas.
    assert r.json()["tags_envio"] == [".pi"]
    # Quem não vê as conferências de todos só vê as suas.
    assert r.json()["data"][0]["conferido"] is False
    r = await _pegar(client, "/saidas", sku="a001.pi", de=DIA, ate=DIA)
    assert r.status_code == 200 and [x["quantidade"] for x in r.json()] == [2]
    for sku in ("a001.ci", "nao-existe.pi", "dg001.pi+a001.pi", "", "A001.PI-x"):
        for rota in ("/entradas", "/saidas"):
            r = await _pegar(client, rota, sku=sku, de=DIA, ate=DIA)
            assert (r.status_code, r.json()["detail"]) == (403, {"code": "tag_not_allowed"})
    auth_as(sem_tag)
    for rota in ("", "/entradas", "/saidas"):
        r = await _pegar(client, rota, sku="a001.pi", de=DIA, ate=DIA)
        assert (r.status_code, r.json()["detail"]) == (403, {"code": "no_stock_tag"})
    # Administrador: tudo (17/12/2026: e os 2 que só o ERP tem); fora da lista (exista ou não), 404.
    auth_as(cena.admin)
    assert len((await _pegar(client, "", de=DIA, ate=DIA)).json()["data"]) == 5 + len(SO_NO_ERP)
    for sku in ("nao-existe", "x001.ci", "k001.ci", "frete.ci", "dg001.pi+a001.pi", "7"):
        r = await _pegar(client, "/saidas", sku=sku, de=DIA, ate=DIA)
        assert r.status_code == 404, sku
        assert r.json()["detail"] == {
            "code": "nao_encontrado",
            "message": "Produto não encontrado.",
        }


# --------------------------------------------------------------- detalhe


@pytest.mark.asyncio
async def test_saidas_menos_3_sao_2_manuais_e_1_venda_e_a_sem_pedido_e_ajuste(
    db, client, auth_as, erp, cena
):
    m1 = lancar(erp, "a001.ci", -3, brasilia(DIA, 10))
    ligar(erp, m1, "S7", 2, "saida", brasilia(DIA, 9, 59), "avaria", "harry potter")
    ligar(erp, m1, "330100", 1, "envio", brasilia(DIA, 9, 58))
    lancar(erp, "a001.ci", -4, brasilia(DIA, 15))  # saída sem pedido
    m3 = lancar(erp, "a001.ci", -2, brasilia(DIA, 16))
    m4 = lancar(erp, "a001.ci", -1, brasilia(DIA, 16, 1))
    ligar(erp, m3, "330200", 2, "envio", brasilia(DIA, 15, 59))  # um pedido em dois lançamentos
    ligar(erp, m4, "330200", 1, "envio", brasilia(DIA, 15, 59))
    m5 = lancar(erp, "a001.ci", -10, brasilia(DIA, 17))
    ligar(erp, m5, "T12", 10, "transferencia", brasilia(DIA, 16, 59), "ci --> pi")
    db.add(
        EstoqueTransferencia(
            numero=12,
            idem_key="k-" + uuid.uuid4().hex,
            criado_por_nome="joana",
            observacao="ci --> pi",
        )
    )
    await db.commit()
    auth_as(cena.admin)
    r = await _pegar(client, "/saidas", sku="a001.ci", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    assert r.json() == [
        {
            "data_hora": "2026-12-01T16:59:00-03:00",
            "quem": "joana",
            "quantidade": 10,
            "observacao": "ci --> pi",
            "pedido": None,
            "canal": None,
            "numero_loja": None,
        },
        {
            "data_hora": "2026-12-01T15:59:00-03:00",
            "quem": None,
            "quantidade": 3,
            "observacao": None,
            "pedido": "330200",
            "canal": None,  # M-1017: fora de bling_orders
            "numero_loja": None,
        },
        {
            "data_hora": "2026-12-01T15:00:00-03:00",
            "quem": None,
            "quantidade": 4,
            "observacao": "Ajuste automático",
            "pedido": None,
            "canal": None,
            "numero_loja": None,
        },
        {
            "data_hora": "2026-12-01T09:59:00-03:00",
            "quem": "harry potter",
            "quantidade": 2,
            "observacao": "avaria",
            "pedido": None,
            "canal": None,
            "numero_loja": None,
        },
        {
            "data_hora": "2026-12-01T09:58:00-03:00",
            "quem": None,
            "quantidade": 1,
            "observacao": None,
            "pedido": "330100",
            "canal": None,
            "numero_loja": None,
        },
    ]
    lista = (await _pegar(client, "", de=DIA, ate=DIA)).json()["data"]
    assert (
        next(x for x in lista if x["sku"] == "a001.ci")["saida"]
        == 20
        == sum(x["quantidade"] for x in r.json())
    )
    # M-380: na lista, os mesmos pedidos de /saidas, uma vez cada (o 330200 está em dois
    # lançamentos); a saída manual (S7), a transferência (T12) e o ajuste não entram.
    assert next(x for x in lista if x["sku"] == "a001.ci")["pedidos_enviados"] == [
        "330100",
        "330200",
    ]
    assert (await _pegar(client, "/entradas", sku="a001.ci", de=DIA, ate=DIA)).json() == []


async def _loja(db, marketplace, bling_store_id=None) -> Store:
    empresa = Company(
        razao_social="Empresa de teste",
        cnpj=uuid.uuid4().hex[:14],
        apelido=f"e-{uuid.uuid4().hex[:6]}",
    )
    db.add(empresa)
    await db.flush()
    loja = Store(
        company_id=empresa.id,
        marketplace=marketplace,
        status=StoreStatus.ACTIVE,
        bling_store_id=bling_store_id,
    )
    db.add(loja)
    await db.flush()
    return loja


def _bling(numero, numeroloja, bling_id, store=None, loja=None, situacao="9", item=0):
    return BlingOrder(
        numero=numero,
        numeroloja=numeroloja,
        bling_id=bling_id,
        store_id=store.id if store else None,
        loja=loja,
        situacao=situacao,
        item_index=item,
    )


@pytest.mark.asyncio
async def test_m1017_saidas_com_a_plataforma_e_o_numero_nela(db, client, auth_as, erp, cena):
    """Prévia 178, parte 1: cada saída de venda leva o canal e o número do pedido na plataforma
    (o `numeroloja` do Bling, o mesmo da coluna Número da Pedidos); "pedido" continua o nº do Bling.
    Os casos de 17/12 (314893 Temu "PO-…", 314711 Shopee) e as bordas."""
    temu = await _loja(db, Marketplace.TEMU)
    shopee = await _loja(db, Marketplace.SHOPEE, bling_store_id=206081896)
    ml = await _loja(db, Marketplace.ML)
    db.add_all(
        [
            # Uma linha por item: vale a de maior bling_id, fora as excluídas.
            _bling("314893", "PO-029-00323067044470795", 27745568540, store=temu),
            _bling("314893", "PO-029-00323067044470795", 27745568540, store=temu, item=1),
            # Sem store_id: a loja de mesmo id no Bling.
            _bling("314711", "2612162AWPSD54", 27734019833, loja="206081896"),
            # O ML de carrinho: o Bling grava o pack em numeroloja (como a Pedidos mostra).
            _bling("309407", "2000016107271005", 27000000001, store=ml),
            _bling("309407", "2000099999999999", 27000000002, store=ml, situacao="excluido"),
            # Sem loja e "PO-": Temu (store_sales._copy_channel).
            _bling("330300", "PO-211-0001", 27000000003),
            # Número igual ao do Bling, vazio, e loja que não se acha.
            _bling("330400", "330400", 27000000004, store=shopee),
            _bling("330500", "", 27000000005, store=shopee),
            _bling("330600", "ABC-1", 27000000006, loja="999"),
        ]
    )
    await db.commit()
    numeros = ["314893", "314711", "309407", "330300", "330400", "330500", "330600", "330700"]
    for i, numero in enumerate(numeros):
        mov = lancar(erp, "a001.ci", -1, brasilia(DIA, 10, i))
        ligar(erp, mov, numero, 1, "envio", brasilia(DIA, 10, i))
    manual = lancar(erp, "a001.ci", -1, brasilia(DIA, 11))
    ligar(erp, manual, "S9", 1, "saida", brasilia(DIA, 11), "avaria", "joana")
    entrada = lancar(erp, "a001.ci", 2, brasilia(DIA, 12))
    ligar(erp, entrada, "E9", 2, "entrada", brasilia(DIA, 12), "compra", "joana")
    auth_as(cena.admin)
    r = await _pegar(client, "/saidas", sku="a001.ci", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    por_pedido = {x["pedido"]: (x["canal"], x["numero_loja"]) for x in r.json()}
    assert por_pedido == {
        "314893": ("temu", "PO-029-00323067044470795"),
        "314711": ("shopee", "2612162AWPSD54"),
        "309407": ("ml", "2000016107271005"),
        "330300": ("temu", "PO-211-0001"),
        "330400": ("shopee", None),
        "330500": ("shopee", None),
        "330600": (None, "ABC-1"),
        "330700": (None, None),  # fora de bling_orders
        None: (None, None),  # a saída manual
    }
    # A ordem e os campos de hoje não mudam; as Entradas não ganham nada.
    assert [x["pedido"] for x in r.json()] == [None, *reversed(numeros)]
    entradas = (await _pegar(client, "/entradas", sku="a001.ci", de=DIA, ate=DIA)).json()
    assert entradas and all(
        set(x) == {"data_hora", "quem", "quantidade", "observacao"} for x in entradas
    )


@pytest.mark.asyncio
async def test_m1017_uma_leitura_por_pedaco_e_erro_nao_derruba(
    db, client, auth_as, erp, cena, monkeypatch
):
    """Uma leitura de bling_orders por pedaço de números (nunca uma por linha); a leitura que
    falha deixa o quadro como hoje (canal e numero_loja vazios), com a sessão usável; o vínculo
    que um dia trouxer a plataforma vale por ele mesmo."""
    from sqlalchemy import text

    loja = await _loja(db, Marketplace.SHOPEE)
    db.add_all(_bling(str(330000 + i), f"S{i}", 1000 + i, store=loja) for i in range(5))
    await db.commit()
    for i in range(5):
        mov = lancar(erp, "a001.ci", -1, brasilia(DIA, 9, i))
        ligar(erp, mov, str(330000 + i), 1, "envio", brasilia(DIA, 9, i))
    from sqlalchemy import event

    from tests.conftest import _test_engine

    monkeypatch.setattr(svc, "PEDACO_PEDIDOS", 2)
    consultas: list[str] = []

    def anotar(_conn, _cursor, comando, *_resto):
        if "bling_orders" in comando:
            consultas.append(comando)

    auth_as(cena.admin)
    event.listen(_test_engine.sync_engine, "before_cursor_execute", anotar)
    try:
        r = await _pegar(client, "/saidas", sku="a001.ci", de=DIA, ate=DIA)
    finally:
        event.remove(_test_engine.sync_engine, "before_cursor_execute", anotar)
    assert r.status_code == 200, r.text
    assert len(consultas) == 3  # 5 números em pedaços de 2, nunca um por linha
    assert [x["numero_loja"] for x in r.json()] == ["S4", "S3", "S2", "S1", "S0"]
    # As Entradas nem leem bling_orders.
    consultas.clear()
    event.listen(_test_engine.sync_engine, "before_cursor_execute", anotar)
    try:
        assert (await _pegar(client, "/entradas", sku="a001.ci", de=DIA, ate=DIA)).json() == []
    finally:
        event.remove(_test_engine.sync_engine, "before_cursor_execute", anotar)
    assert consultas == []

    async def quebra(session, numeros):
        await session.execute(text("SELECT * FROM tabela_que_nao_existe"))
        raise AssertionError("não chega aqui")

    monkeypatch.setattr(svc, "_plataformas_dos_pedidos", quebra)
    r = await _pegar(client, "/saidas", sku="a001.ci", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    assert [(x["pedido"], x["canal"], x["numero_loja"]) for x in r.json()][0] == (
        "330004",
        None,
        None,
    )
    # A sessão segue usável depois do savepoint.
    assert (await db.execute(text("SELECT 1"))).scalar_one() == 1


@pytest.mark.asyncio
async def test_m1017_vinculo_com_a_plataforma_vale_por_ele(db, monkeypatch, cena):
    """Quando a rota do ERP trouxer canal/numero_loja no vínculo VENDA, valem esses e bling_orders
    nem é lido para aquele pedido."""
    lidos: list[list[str]] = []

    async def ler(session, numeros):
        lidos.append(sorted(numeros))
        return {"2": ("ml", "2000-ML"), "3": ("shopee", "SHP-3")}

    async def erp_falso(rota, params):
        hora = brasilia(DIA, 10).isoformat()
        return {
            "lancamentos": [
                {
                    "fisico": "-2",
                    "criado_em": hora,
                    "vinculos": [
                        {
                            "origem": "envio",
                            "numero": "1",
                            "quantidade": "1",
                            "hora": hora,
                            "canal": "Site",
                            "numero_loja": "SITE-1",
                        },
                        {"origem": "envio", "numero": "2", "quantidade": "1", "hora": hora},
                        # Só o número, sem o canal: como se não tivesse; bling_orders completa.
                        {
                            "origem": "envio",
                            "numero": "3",
                            "quantidade": "1",
                            "hora": hora,
                            "numero_loja": "SHP-3",
                        },
                    ],
                }
            ]
        }

    async def no_centro(*_a, **_k):
        return True

    async def produto(*_a, **_k):
        return "a001.ci"

    monkeypatch.setattr(svc, "_plataformas_dos_pedidos", ler)
    monkeypatch.setattr(svc, "ler_erp", erp_falso)
    monkeypatch.setattr(svc, "_no_centro", no_centro)
    monkeypatch.setattr(svc, "_produto_da_lista", produto)
    out = await svc.lancamentos(db, cena.admin, "a001.ci", date(2026, 12, 1), date(2026, 12, 1), -1)
    assert {x["pedido"]: (x["canal"], x["numero_loja"]) for x in out} == {
        "1": ("site", "SITE-1"),
        "2": ("ml", "2000-ML"),
        "3": ("shopee", "SHP-3"),
    }
    assert lidos == [["2", "3"]]  # o 1 vale pelo vínculo; o 3 (sem canal) vai a bling_orders


@pytest.mark.asyncio
async def test_m953_quem_sai_com_o_nome_nunca_o_email(db, client, auth_as, erp, cena, make_user):
    """O ERP guarda o e-mail de quem lançou (X-ERP-Actor): Entradas e Saídas mostram o nome. Sem
    pessoa ou sem nome = "—"; o rótulo de robô e o nome pronto passam como vieram."""
    ana = await make_user(email=f"ana-{uuid.uuid4().hex[:6]}@davinci-test.com")
    ana.name = "Ana Inventada"
    sem = await make_user(email=f"sem-{uuid.uuid4().hex[:6]}@davinci-test.com")
    await db.commit()
    quem = [ana.email.upper(), sem.email, "saiu@davinci-test.com", "Base anterior", "joana", None]
    for hora, (origem, sinal) in enumerate((("entrada", 1), ("saida", -1)), start=9):
        for n, q in enumerate(quem):
            mov = lancar(erp, "a001.ci", sinal, brasilia(DIA, hora, n))
            ligar(erp, mov, f"M{hora}{n}", 1, origem, brasilia(DIA, hora, n), None, q)
    auth_as(cena.admin)
    for rota in ("/entradas", "/saidas"):
        r = await _pegar(client, rota, sku="a001.ci", de=DIA, ate=DIA)
        assert r.status_code == 200, r.text
        assert [x["quem"] for x in reversed(r.json())] == [
            "Ana Inventada", "—", "—", "Base anterior", "joana", None,
        ], rota
        assert "@" not in r.text


@pytest.mark.asyncio
async def test_entradas_mais_12_sao_10_da_entrada_e_2_de_ajuste(db, client, auth_as, erp, cena):
    m1 = lancar(erp, "a001.ci", 12, brasilia(DIA, 11))
    ligar(erp, m1, "E3", 10, "entrada", brasilia(DIA, 10, 59), "", "harry potter")
    lancar(erp, "a001.ci", 500, brasilia(DIA, 6), motivo=relatorio.OPENING)
    auth_as(cena.admin)
    r = await _pegar(client, "/entradas", sku="A001.CI", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    assert r.json() == [
        {
            "data_hora": "2026-12-01T11:00:00-03:00",
            "quem": None,
            "quantidade": 2,
            "observacao": "Ajuste automático",
        },
        {
            "data_hora": "2026-12-01T10:59:00-03:00",
            "quem": "harry potter",
            "quantidade": 10,
            "observacao": None,
        },
    ]


@pytest.mark.asyncio
async def test_mais_de_100_sem_limite_e_a_soma_da_lista(db, client, auth_as, erp, cena):
    for n in range(101):
        lancar(erp, "a001.pi", -1, brasilia(DIA, 9) + timedelta(minutes=n))
    auth_as(cena.admin)
    linhas = (await _pegar(client, "/saidas", sku="a001.pi", de=DIA, ate=DIA)).json()
    assert len(linhas) == 101 and linhas[0]["data_hora"] == "2026-12-01T10:40:00-03:00"
    assert all(x["observacao"] == "Ajuste automático" for x in linhas)
    lista = (await _pegar(client, "", de=DIA, ate=DIA)).json()["data"]
    assert next(x for x in lista if x["sku"] == "a001.pi")["saida"] == 101


@pytest.mark.asyncio
async def test_erp_fora_e_503_nunca_zero(client, auth_as, erp, cena, monkeypatch):
    auth_as(cena.admin)

    def fora(_request):
        raise httpx.ConnectError("fora")

    for transporte in (
        httpx.MockTransport(fora),
        httpx.MockTransport(lambda _r: httpx.Response(500, json={"code": "x"})),
        httpx.MockTransport(lambda _r: httpx.Response(200, text="não é json")),
        httpx.MockTransport(lambda _r: httpx.Response(200, json={"produtos": [{"sku": 1}]})),
        httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"lancamentos": [{"fisico": "x"}]})
        ),
    ):
        monkeypatch.setattr(svc, "_TRANSPORTE_ERP", transporte)
        for rota in ("", "/entradas", "/saidas"):
            r = await _pegar(client, rota, sku="a001.ci", de=DIA, ate=DIA)
            if r.status_code == 200:  # a resposta que só serve a uma das rotas
                continue
            assert r.status_code == 503, r.text
            assert r.json()["detail"] == {
                "code": "movimentacao_indisponivel",
                "message": "Não foi possível ler a movimentação.",
            }
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", httpx.MockTransport(fora))
    for rota in ("", "/entradas", "/saidas"):
        assert (await _pegar(client, rota, sku="a001.ci", de=DIA, ate=DIA)).status_code == 503


@pytest.mark.asyncio
async def test_uma_pergunta_ao_erp_para_a_lista_inteira(client, auth_as, erp, cena, monkeypatch):
    """Sem consulta por produto: a lista faz UMA leitura das somas, (M-380) UMA dos pedidos
    enviados e (17/12/2026) UMA da estoque-consulta no ERP, para todos os códigos, com cabeçalhos
    de leitura."""
    pedidos = []
    original = svc._TRANSPORTE_ERP

    class Contando(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            pedidos.append(request)
            return await original.handle_async_request(request)

    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", Contando())
    auth_as(cena.admin)
    assert (await _pegar(client, "", de="2026-11-02", ate=DIA)).status_code == 200
    assert len(pedidos) == 3
    assert sorted(p.url.path for p in pedidos) == [
        "/api/erp-local/estoque-consulta",
        "/api/erp-local/movimentacao",
        "/api/erp-local/movimentacao/pedidos",
    ]
    for p in pedidos:
        assert p.url.host == _host_do_erp()
        assert p.headers["x-erp-role"] == "user"
        assert "sku" not in p.url.params


# --------------------------------------------------------------- M-380: pedidos enviados

DIA2 = "2026-12-02"


def _saidas_m380(erp) -> None:
    """Vendas, manuais e transferência de a001.ci e a001.pi nos dias 1 e 2."""
    # Pedido com dois códigos: aparece nos dois.
    m = lancar(erp, "a001.ci", -1, brasilia(DIA, 9))
    ligar(erp, m, "330300", 1, "envio", brasilia(DIA, 8, 59))
    m = lancar(erp, "a001.pi", -1, brasilia(DIA, 9))
    ligar(erp, m, "330300", 1, "envio", brasilia(DIA, 8, 59))
    # Pedido em dois lançamentos do mesmo código: uma vez.
    m3 = lancar(erp, "a001.ci", -2, brasilia(DIA, 10))
    m4 = lancar(erp, "a001.ci", -1, brasilia(DIA, 10, 1))
    ligar(erp, m3, "330301", 2, "envio", brasilia(DIA, 9, 59))
    ligar(erp, m4, "330301", 1, "envio", brasilia(DIA, 9, 59))
    # Saída manual, transferência e o resto do lançamento ("Ajuste automático"): fora.
    m = lancar(erp, "a001.ci", -5, brasilia(DIA, 11))
    ligar(erp, m, "S7", 2, "saida", brasilia(DIA, 10, 59), "avaria", "harry potter")
    ligar(erp, m, "T12", 2, "transferencia", brasilia(DIA, 10, 59), "ci --> pi")
    lancar(erp, "a001.pi", -4, brasilia(DIA, 15))  # saída sem pedido
    # Entrada (devolução, por exemplo) com o mesmo número de venda: não é saída.
    m = lancar(erp, "a001.pi", 1, brasilia(DIA, 16))
    ligar(erp, m, "330399", 1, "envio", brasilia(DIA, 15, 59))
    # Lançamento às 23:30 de Brasília (02:30 UTC do dia 2): é do dia 1.
    m = lancar(erp, "a001.ci", -1, brasilia(DIA, 23, 30))
    ligar(erp, m, "330302", 1, "envio", brasilia(DIA, 23, 29))
    # Pedido que saiu (shipped_at) às 23:58 do dia 1, lançamento às 00:05 do dia 2: é do dia 2.
    m = lancar(erp, "a001.pi", -1, brasilia(DIA2, 0, 5))
    ligar(erp, m, "330303", 1, "envio", brasilia(DIA, 23, 58))
    # Pedido em dois dias no mesmo código.
    m8 = lancar(erp, "a001.pi", -1, brasilia(DIA, 12))
    m9 = lancar(erp, "a001.pi", -1, brasilia(DIA2, 12))
    ligar(erp, m8, "330304", 1, "envio", brasilia(DIA, 11, 59))
    ligar(erp, m9, "330304", 1, "envio", brasilia(DIA2, 11, 59))


@pytest.mark.asyncio
async def test_m380_pedidos_enviados_de_cada_codigo(db, client, auth_as, erp, cena):
    _saidas_m380(erp)
    auth_as(cena.admin)

    async def pedidos_da_lista(de, ate):
        r = await _pegar(client, "", de=de, ate=ate)
        assert r.status_code == 200, r.text
        # O dia de cada pedido fica no servidor: a linha só ganha pedidos_enviados.
        assert all(set(x) == CAMPOS for x in r.json()["data"])
        return {x["sku"]: x["pedidos_enviados"] for x in r.json()["data"]}

    assert await pedidos_da_lista(DIA, DIA) == {
        "a001.ci": ["330300", "330301", "330302"],
        "a001.pi": ["330300", "330304"],
        "a002.pi": [],
        "b009.pi": [],
        "z2825": [],
        **dict.fromkeys(SO_NO_ERP, []),  # 17/12/2026: só no ERP
    }
    dois = await pedidos_da_lista(DIA, DIA2)
    assert dois["a001.ci"] == ["330300", "330301", "330302"]
    assert dois["a001.pi"] == ["330300", "330303", "330304"]
    so_dia2 = await pedidos_da_lista(DIA2, DIA2)
    assert (so_dia2["a001.ci"], so_dia2["a001.pi"]) == ([], ["330303", "330304"])

    # Os mesmos pedidos que /saidas mostra, código a código.
    for sku in ("a001.ci", "a001.pi"):
        saidas = (await _pegar(client, "/saidas", sku=sku, de=DIA, ate=DIA2)).json()
        assert {x["pedido"] for x in saidas if x["pedido"]} == set(dois[sku]), sku

    # O dia de cada pedido, no servidor: o do lançamento em Brasília, nunca o shipped_at.
    d1, d2 = date(2026, 12, 1), date(2026, 12, 2)
    dias = await svc.pedidos_enviados(d1, d2)
    assert dias == {
        "a001.ci": {"330300": [d1], "330301": [d1], "330302": [d1]},
        "a001.pi": {"330300": [d1], "330303": [d2], "330304": [d1, d2]},
    }
    # A leitura do ERP, uma para todos os códigos, com os dias em texto.
    with erp.connection() as banco:
        lido = relatorio.shipped_orders(banco, DIA, DIA2)
    assert lido["produtos"] == [
        {
            "sku": "a001.ci",
            "pedidos": [
                {"numero": "330300", "dias": [DIA]},
                {"numero": "330301", "dias": [DIA]},
                {"numero": "330302", "dias": [DIA]},
            ],
        },
        {
            "sku": "a001.pi",
            "pedidos": [
                {"numero": "330300", "dias": [DIA]},
                {"numero": "330303", "dias": [DIA2]},
                {"numero": "330304", "dias": [DIA, DIA2]},
            ],
        },
    ]
    # Rodar 2x: o mesmo.
    assert await pedidos_da_lista(DIA, DIA2) == dois


@pytest.mark.asyncio
async def test_m380_kit_o_pedido_aparece_em_cada_peca(db, client, auth_as, erp, cena):
    """O kit do ERP (demo.kit = demo.aparelho + demo.fone) vendido: o espelho liga a venda à
    saída de cada peça, e o pedido aparece nas duas linhas, como em /saidas."""
    for sku in ("demo.aparelho", "demo.fone"):
        db.add(
            Product(
                user_id=cena.admin.id,
                sku=sku,
                name=sku,
                stock=1,
                reserved_stock=0,
                min_stock=0,
                situacao="A",
                formato="S",
            )
        )
    await db.commit()
    lancar(erp, "demo.aparelho", -1, brasilia(DIA, 10))
    lancar(erp, "demo.fone", -1, brasilia(DIA, 10))
    venda = {
        "number": "330900",
        "shipped": brasilia(DIA, 9, 59).isoformat(),
        "situation": "15",
        "items": [{"sku": "demo.kit", "quantity": 1}],
    }
    agora = brasilia(DIA, 12).astimezone(UTC)
    assert bling_mirror.attribute(erp, lambda _sql: [venda], now=agora) == {"pairs": 2}
    auth_as(cena.admin)
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    linhas = {x["sku"]: x for x in r.json()["data"]}
    for sku in ("demo.aparelho", "demo.fone"):
        assert linhas[sku]["pedidos_enviados"] == ["330900"], sku
        saidas = (await _pegar(client, "/saidas", sku=sku, de=DIA, ate=DIA)).json()
        assert [x["pedido"] for x in saidas] == ["330900"], sku


@pytest.mark.asyncio
async def test_m380_usuario_de_uma_tag_so_os_pedidos_das_suas_linhas(
    db, client, auth_as, erp, cena, monkeypatch
):
    monkeypatch.setattr(svc, "SO_ADMINISTRADOR", False)
    _saidas_m380(erp)
    pi = await _usuario(db, "operador pi", UserRole.USER, tags=["pi"])
    auth_as(pi)
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    assert {x["sku"]: x["pedidos_enviados"] for x in r.json()["data"]} == {
        "a001.pi": ["330300", "330304"],
        "a002.pi": [],
        "b009.pi": [],
    }


@pytest.mark.asyncio
async def test_m380_leitura_dos_pedidos_fora_e_503_nunca_zero(
    client, auth_as, erp, cena, monkeypatch
):
    """As somas respondem, a leitura dos pedidos não: 503, nunca pedidos vazios."""
    original = svc._TRANSPORTE_ERP
    auth_as(cena.admin)

    def so_os_pedidos(resposta):
        class SoOsPedidos(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                if request.url.path == svc.ROTA_PEDIDOS:
                    return resposta(request)
                return await original.handle_async_request(request)

        return SoOsPedidos()

    def fora(_request):
        raise httpx.ConnectError("fora")

    def passou_do_tempo(_request):
        raise httpx.ReadTimeout("tempo")

    def pedido(numero, dias):
        return {"produtos": [{"sku": "a001.ci", "pedidos": [{"numero": numero, "dias": dias}]}]}

    for resposta in (
        fora,
        passou_do_tempo,
        lambda _r: httpx.Response(404, json={"detail": "Not Found"}),  # ERP sem a rota nova
        lambda _r: httpx.Response(500, json={"code": "x"}),
        lambda _r: httpx.Response(200, text="não é json"),
        lambda _r: httpx.Response(200, json=[]),
        lambda _r: httpx.Response(200, json={"produtos": [{"sku": "a001.ci"}]}),
        lambda _r: httpx.Response(200, json=pedido("", [DIA])),
        lambda _r: httpx.Response(200, json=pedido(330300, [DIA])),
        lambda _r: httpx.Response(200, json=pedido("330300", ["01/12/2026"])),
        lambda _r: httpx.Response(200, json=pedido("330300", ["2026-02-30"])),
    ):
        monkeypatch.setattr(svc, "_TRANSPORTE_ERP", so_os_pedidos(resposta))
        r = await _pegar(client, "", de=DIA, ate=DIA)
        assert r.status_code == 503, r.text
        assert r.json()["detail"] == {
            "code": "movimentacao_indisponivel",
            "message": "Não foi possível ler a movimentação.",
        }
        # O detalhe não lê os pedidos: segue respondendo.
        r = await _pegar(client, "/saidas", sku="a001.ci", de=DIA, ate=DIA)
        assert r.status_code == 200, r.text
    # A leitura boa volta: 200.
    monkeypatch.setattr(svc, "_TRANSPORTE_ERP", original)
    assert (await _pegar(client, "", de=DIA, ate=DIA)).status_code == 200


# --------------------------------------------------------------- M-381: pedidos conferidos


def vender(erp, sku, pedido, quando) -> None:
    """Uma saída com pedido, lançada em `quando`."""
    ligar(erp, lancar(erp, sku, -1, quando), pedido, 1, "envio", quando - timedelta(minutes=1))


def marcar(db, quem, sku, dia, criada, mexida=None, conferido=True, **campos) -> None:
    """Uma marca de stock_checks como POST /api/estoque/check a deixa (horas de Brasília)."""
    db.add(
        StockCheck(
            user_id=quem.id,
            reference_id=sku,
            reference_date=date.fromisoformat(dia),
            conferido=conferido,
            created_at=criada,
            updated_at=mexida or criada,
            **{"section": "estoque", **campos},
        )
    )


async def _conferidos_da_lista(client, de, ate) -> dict[str, list[str]]:
    """{código: pedidos_conferidos}, só os códigos com algum."""
    r = await _pegar(client, "", de=de, ate=ate)
    assert r.status_code == 200, r.text
    for x in r.json()["data"]:
        assert set(x) == CAMPOS
        assert set(x["pedidos_conferidos"]) <= set(x["pedidos_enviados"])
    return {x["sku"]: x["pedidos_conferidos"] for x in r.json()["data"] if x["pedidos_conferidos"]}


# (caso, conta?, marca): a saída é às 10:00 do dia D; a marca, (dias depois de D, hora, minuto) em
# que a linha nasceu e em que foi mexida por último.
CASOS_M381 = [
    ("marcada no dia", True, {"criada": (0, 18, 0)}),
    ("marcada no dia seguinte", False, {"criada": (1, 8, 0)}),
    ("marcada no dia e desmarcada", False, {"criada": (0, 18, 0), "conferido": False}),
    (
        "marcada no dia, desmarcada e marcada de novo no dia seguinte",
        True,
        {"criada": (0, 18, 0), "mexida": (1, 9, 0)},
    ),
    (
        "marcada no dia e de novo depois, com outro saldo",
        True,
        {"criada": (0, 18, 0), "mexida": (3, 9, 0), "saldo_virtual": 7, "reserved": 1},
    ),
    ("linha de antes do dia, não mexida no dia", False, {"criada": (-2, 9, 0)}),
    (
        "linha de antes do dia, mexida antes e depois, não no dia",
        False,
        {"criada": (-2, 9, 0), "mexida": (1, 9, 0)},
    ),
    (
        "linha de antes do dia, mexida por último no dia",
        True,
        {"criada": (-2, 9, 0), "mexida": (0, 9, 0)},
    ),
    # 23:30 de Brasília é 02:30 UTC do dia seguinte.
    ("às 23:30 do dia", True, {"criada": (0, 23, 30)}),
    ("às 00:00 do dia", True, {"criada": (0, 0, 0)}),
    ("às 23:30 da véspera", False, {"criada": (-1, 23, 30)}),
    ("às 00:05 do dia seguinte", False, {"criada": (1, 0, 5)}),
    ("sem marca", False, None),
    ("marca de outra aba (Pedidos)", False, {"criada": (0, 18, 0), "section": "pedido"}),
    ("marca de outro código", False, {"criada": (0, 18, 0), "sku": "a001.pi"}),
]


@pytest.mark.asyncio
async def test_m381_so_a_marca_feita_no_dia_da_saida(db, client, auth_as, erp, cena):
    """Um dia por caso, no mesmo código: cada dia sozinho e todos juntos (dia a dia)."""
    inicio = date(2026, 11, 10)
    esperados = []
    for n, (_, conta, marca) in enumerate(CASOS_M381):
        dia, pedido = inicio + timedelta(days=n), f"3400{n:02d}"
        vender(erp, "a001.ci", pedido, brasilia(dia.isoformat(), 10))
        if conta:
            esperados.append(pedido)
        if marca is None:
            continue
        campos = dict(marca)
        for campo in ("criada", "mexida"):
            if campo in campos:
                dias, hora, minuto = campos[campo]
                quando = (dia + timedelta(days=dias)).isoformat()
                campos[campo] = brasilia(quando, hora, minuto)
        marcar(db, cena.admin, campos.pop("sku", "a001.ci"), dia.isoformat(), **campos)
    await db.commit()
    auth_as(cena.admin)
    for n, (caso, conta, _) in enumerate(CASOS_M381):
        dia = (inicio + timedelta(days=n)).isoformat()
        vistos = await _conferidos_da_lista(client, dia, dia)
        assert vistos == ({"a001.ci": [f"3400{n:02d}"]} if conta else {}), caso
    fim = (inicio + timedelta(days=len(CASOS_M381) - 1)).isoformat()
    assert await _conferidos_da_lista(client, inicio.isoformat(), fim) == {"a001.ci": esperados}


@pytest.mark.asyncio
async def test_m381_pedido_em_dois_dias_e_em_dois_codigos(db, client, auth_as, erp, cena):
    # 330304: a001.pi nos dias 1 e 2; 330303: lançado às 00:05 do dia 2 (saiu às 23:58 do 1);
    # 330300: a001.ci e a001.pi no dia 1.
    _saidas_m380(erp)
    marcar(db, cena.admin, "a001.pi", DIA2, brasilia(DIA2, 18))
    marcar(db, cena.admin, "a001.pi", DIA, brasilia(DIA2, 18))  # o dia 1, marcado só no dia 2
    await db.commit()
    auth_as(cena.admin)
    assert await _conferidos_da_lista(client, DIA, DIA) == {}
    assert await _conferidos_da_lista(client, DIA2, DIA2) == {"a001.pi": ["330303", "330304"]}
    # Vários dias: vale o pedido com um dia que vale; os do dia 1 continuam fora.
    assert await _conferidos_da_lista(client, DIA, DIA2) == {"a001.pi": ["330303", "330304"]}
    # A marca é do código: o pedido dos dois códigos conta só no que foi conferido.
    marcar(db, cena.admin, "a001.ci", DIA, brasilia(DIA, 18))
    await db.commit()
    assert await _conferidos_da_lista(client, DIA, DIA) == {
        "a001.ci": ["330300", "330301", "330302"]
    }


@pytest.mark.asyncio
async def test_m381_marca_de_outra_pessoa_vista_e_nao_vista(
    db, client, auth_as, erp, cena, monkeypatch
):
    monkeypatch.setattr(svc, "SO_ADMINISTRADOR", False)
    vender(erp, "a001.pi", "340100", brasilia(DIA, 10))
    vender(erp, "a001.ci", "340101", brasilia(DIA, 10))
    cairo = await _usuario(db, "cairo sa", UserRole.USER, tags=["pi"])
    joana = await _usuario(db, "joana", UserRole.USER, tags=["pi"])
    ve_todas = {**VER, "controle_estoque_see_all": True}
    gerente = await _usuario(db, "gerente", UserRole.USER, tags=["pi"], perms=ve_todas)
    # O Cairo marcou no dia; o administrador e a Joana, só no dia seguinte (a marca mais nova).
    marcar(db, cairo, "a001.pi", DIA, brasilia(DIA, 18))
    marcar(db, joana, "a001.pi", DIA, brasilia(DIA2, 8))
    marcar(db, cena.admin, "a001.pi", DIA, brasilia(DIA2, 9))
    marcar(db, cairo, "a001.ci", DIA, brasilia(DIA, 18))
    await db.commit()

    async def linha(quem, de=DIA, ate=DIA):
        auth_as(quem)
        r = await _pegar(client, "", de=de, ate=ate)
        assert r.status_code == 200, r.text
        x = next(x for x in r.json()["data"] if x["sku"] == "a001.pi")
        return x["pedidos_conferidos"], x["conferido_por"], x["conferido_em"]

    # Quem vê todas: basta uma marca que valha; conferido_por/em continuam os da mais nova.
    for quem in (cena.admin, gerente):
        assert await linha(quem) == (["340100"], "harry potter", "2026-12-02T09:00:00-03:00")
    # Os outros: só a própria marca.
    assert await linha(cairo) == (["340100"], "cairo sa", "2026-12-01T18:00:00-03:00")
    assert await linha(joana) == ([], "joana", "2026-12-02T08:00:00-03:00")
    # Usuário de uma tag: só as linhas dela, mesmo com marca sua em outro código.
    auth_as(cairo)
    assert await _conferidos_da_lista(client, DIA, DIA) == {"a001.pi": ["340100"]}
    auth_as(cena.admin)
    assert await _conferidos_da_lista(client, DIA, DIA) == {
        "a001.ci": ["340101"],
        "a001.pi": ["340100"],
    }


@pytest.mark.asyncio
async def test_m381_marca_pelo_codigo_do_davinci_pedido_pelo_do_erp(db, client, auth_as, erp, cena):
    """O DaVinci escreve A003.SP; o ERP, a003.sp: a marca vale pelo código do DaVinci."""
    erp.command("criar-a003", "product.create", {"sku": "a003.sp", "name": "Fone A003"})
    await _produto(db, cena, "A003.SP")
    vender(erp, "a003.sp", "340200", brasilia(DIA, 10))
    vender(erp, "a003.sp", "340201", brasilia(DIA2, 10))
    marcar(db, cena.admin, "A003.SP", DIA, brasilia(DIA, 18))
    marcar(db, cena.admin, "a003.sp", DIA2, brasilia(DIA2, 18))  # não é o código da lista
    await db.commit()
    auth_as(cena.admin)
    assert await _conferidos_da_lista(client, DIA, DIA2) == {"A003.SP": ["340200"]}


async def _produto(db, cena, sku) -> None:
    db.add(
        Product(
            user_id=cena.admin.id,
            sku=sku,
            name=sku,
            stock=1,
            reserved_stock=0,
            min_stock=0,
            situacao="A",
            formato="S",
        )
    )
    await db.commit()


@pytest.mark.asyncio
async def test_m381_marca_pela_caixinha_de_verdade(db, client, auth_as, erp, cena, monkeypatch):
    """Pelo POST /api/estoque/check de hoje: a marca de hoje vale para a saída de hoje, a marca
    feita hoje para ontem não; desmarcar tira, marcar de novo devolve. Sem a tolerância de 05/12 a
    13/12/2026 (hoje e ontem são os dias de verdade e podem cair nela)."""
    monkeypatch.setattr(svc, "TOLERANCIA_M381", None)
    agora = datetime.now(BRT)
    hoje, ontem = agora.date().isoformat(), (agora.date() - timedelta(days=1)).isoformat()
    vender(erp, "a001.ci", "340300", brasilia(hoje, 0, 1))
    vender(erp, "a001.ci", "340301", brasilia(ontem, 12))
    auth_as(cena.admin)

    async def conferir(dia, conferido):
        params = {
            "section": "estoque",
            "reference_id": "a001.ci",
            "reference_date": dia,
            "conferido": str(conferido).lower(),
        }
        r = await client.post("/api/estoque/check", params=params)
        assert r.status_code == 200, r.text

    assert await _conferidos_da_lista(client, ontem, hoje) == {}
    await conferir(hoje, False)  # desmarcar sem marca: não conta
    await conferir(ontem, True)
    assert await _conferidos_da_lista(client, ontem, hoje) == {}
    for marcado in (True, False, True):
        await conferir(hoje, marcado)
        esperado = {"a001.ci": ["340300"]} if marcado else {}
        assert await _conferidos_da_lista(client, ontem, hoje) == esperado


@pytest.mark.asyncio
async def test_m381_tolerancia_de_05_a_13_12(db, client, auth_as, erp, cena, monkeypatch):
    """Dono, 12/12/2026: os dias de 05/12 a 13/12 valem com a marca feita depois, até segunda
    14/12; 04/12 e de 14/12 em diante, só a feita no próprio dia. A cerca das marcas e o
    "desmarcado" continuam valendo."""
    assert svc.TOLERANCIA_M381 == (date(2026, 12, 5), date(2026, 12, 13))
    assert svc.PRAZO_M381 == date(2026, 12, 14)
    monkeypatch.setattr(svc, "SO_ADMINISTRADOR", False)
    paris = await _usuario(db, "paris", UserRole.USER, tags=["pi"])
    joana = await _usuario(db, "joana", UserRole.USER, tags=["pi"])
    # (dia da saída, pedido, quem marcou, dias depois do dia em que a marca foi feita, conferido?)
    casos = [
        ("2026-12-04", "360104", paris, 1, True),  # véspera da tolerância: não conta
        ("2026-12-05", "360105", paris, 3, True),  # 1º dia: conta
        ("2026-12-07", "360107", paris, 1, True),  # o caso do .pi (07/12 marcado em 08/12)
        ("2026-12-09", "360109", paris, 0, True),  # no próprio dia: conta como sempre
        ("2026-12-10", "360110", joana, 2, True),  # outra pessoa, 2 dias depois
        ("2026-12-11", "360111", paris, 1, False),  # desmarcada: não conta
        ("2026-12-14", "360114", paris, 1, True),  # segunda: a trava volta
        ("2026-12-15", "360115", paris, 0, True),  # no próprio dia: conta
    ]
    for dia, pedido, quem, depois, conferido in casos:
        vender(erp, "a001.pi", pedido, brasilia(dia, 10))
        feita = (date.fromisoformat(dia) + timedelta(days=depois)).isoformat()
        marcar(db, quem, "a001.pi", dia, brasilia(feita, 11), conferido=conferido)
    # (dia, pedido, linha nasceu, linha mexida por último): conta se uma das duas cai entre o dia e
    # o fim de segunda 14/12.
    for dia, pedido, criada, mexida in (
        ("2026-12-12", "360112", "2026-12-11", None),  # feita ANTES do dia: não conta
        ("2026-12-08", "360108", "2026-12-07", "2026-12-09"),  # nasceu antes, mexida depois: conta
        ("2026-12-13", "360113", "2026-12-14", "2026-12-20"),  # feita na segunda: conta
        ("2026-12-06", "360106", "2026-12-15", None),  # feita depois do prazo: não conta
    ):
        vender(erp, "a001.pi", pedido, brasilia(dia, 10))
        casos.append((dia, pedido, paris, None, True))
        marcar(
            db,
            paris,
            "a001.pi",
            dia,
            brasilia(criada, 11),
            brasilia(mexida, 11) if mexida else None,
        )
    await db.commit()
    de, ate = "2026-12-04", "2026-12-15"
    todos = ["360105", "360107", "360108", "360109", "360110", "360113", "360115"]

    async def periodo():
        return {k: sorted(v) for k, v in (await _conferidos_da_lista(client, de, ate)).items()}

    auth_as(cena.admin)
    assert await periodo() == {"a001.pi": todos}
    for dia, pedido, *_ in casos:
        esperado = {"a001.pi": [pedido]} if pedido in todos else {}
        assert await _conferidos_da_lista(client, dia, dia) == esperado, dia
    # Quem vê só as próprias marcas: a da Joana não conta para a Paris, e vice-versa.
    auth_as(paris)
    assert await periodo() == {"a001.pi": [p for p in todos if p != "360110"]}
    auth_as(joana)
    assert await periodo() == {"a001.pi": ["360110"]}
    # Sem a tolerância (como fica quando ela sair): só as marcas do próprio dia.
    monkeypatch.setattr(svc, "TOLERANCIA_M381", None)
    auth_as(cena.admin)
    assert await periodo() == {"a001.pi": ["360109", "360115"]}


@pytest.mark.asyncio
async def test_m381_uma_consulta_so_das_marcas(db, client, auth_as, erp, cena):
    from sqlalchemy import event

    from tests.conftest import _test_engine

    vender(erp, "a001.ci", "340400", brasilia(DIA, 10))
    marcar(db, cena.admin, "a001.ci", DIA, brasilia(DIA, 18))
    marcar(db, cena.admin, "a001.ci", "2026-11-20", brasilia("2026-11-20", 18))
    await db.commit()
    consultas = []

    def anotar(_conn, _cursor, comando, *_resto):
        if "stock_checks" in comando:
            consultas.append(comando)

    auth_as(cena.admin)
    event.listen(_test_engine.sync_engine, "before_cursor_execute", anotar)
    try:
        assert await _conferidos_da_lista(client, "2026-11-02", DIA) == {"a001.ci": ["340400"]}
    finally:
        event.remove(_test_engine.sync_engine, "before_cursor_execute", anotar)
    assert len(consultas) == 1


# --------------------------------------------------------------- a Descrição (título limpo)

# Conferidos contra tituloLimpo de erp_local/static/product-title.js (node, 02/12/2026).
CASOS_JS = [
    (("Uranyx A17 Pro Max 8.256 - Preto", "Preto", [], None), "Uranyx A17 Pro Max 8.256"),
    (("Relógio Y - Preto Dourado", "Dourado", [], None), "Relógio Y - Preto Dourado"),
    (("Relógio Y - Preto Dourado", "Preto Dourado", [], None), "Relógio Y"),
    (
        ("Uranyx F110L 8.128 - Preto AVULSO SALVADO", "Preto", ["Salvado"], None),
        "Uranyx F110L 8.128",
    ),
    (
        ("Uranyx F110L 8.128 - Preto AVULSO SALVADO", "Preto", [], None),
        "Uranyx F110L 8.128 SALVADO",
    ),
    # M-462: o AVULSO do fim sai sempre, com qualquer condição ou nenhuma; no meio do nome, fica.
    (("Uranyx C2 4+256 Roxo AVULSO", "Roxo", ["Novo"], None), "Uranyx C2 4+256"),
    (("Fone Uranyx UFB10 - Branco AVULSO", None, [], None), "Fone Uranyx UFB10 - Branco"),
    (("Uranyx P1 4+256 Branco avulso AVULSO", "Branco", [], None), "Uranyx P1 4+256"),
    (("Mala X - Preto AVULSO (DT - 1) SALVADO", "Preto", [], None), "Mala X (DT - 1) SALVADO"),
    (("Parafuso AVULSO de mala", None, [], None), "Parafuso AVULSO de mala"),
    (("Mala Listrada M1 Tiffany", "Azul Tiffany", [], None), "Mala Listrada M1"),
    (("Mala Sorriso M6 - Bordô", "Burgundy", [], None), "Mala Sorriso M6"),
    (
        (
            "Mala 20 - Branca (DT - DTLG014 - DT17)",
            "Branco",
            [],
            {"modelo": "DT-LG014", "cor": "DT17", "fornecedor": "DT Luggage"},
        ),
        "Mala 20",
    ),
    (
        (
            "Mala (OM - PPB810 - Black - Premium - Extensiva / Roda Removivel)",
            None,
            [],
            {"modelo": "PP-B810", "cor": "Black", "fornecedor": "Omaska"},
        ),
        "Mala (Premium - Extensiva / Roda Removivel)",
    ),
    (
        (
            "Mala (DT - XS5426 - DT14)",
            "",
            [],
            {"modelo": "DT-XS5426", "cor": None, "fornecedor": "DT Luggage"},
        ),
        "Mala (DT14)",
    ),
    (
        ("Lote ABS zABS-03 - 2 Mala 28 + Fone", "Preto", [], None),
        "Lote ABS zABS-03 - 2 Mala 28 + Fone",
    ),
    (("Fone Bluetooth Cinza Escura", "Cinza Escuro", [], None), "Fone Bluetooth"),
    (("  Fone   duplo  ", "Rosa", [], None), "  Fone   duplo  "),
    (("Preto", "Preto", [], None), "Preto"),
    (("Kit dg019 - Azul + a020 - Azul", "Azul", [], None), "Kit dg019 + a020 - Azul"),
    (
        (
            "Produto X - Champagn (DT - AB1 - Champagne)",
            "Champagne",
            [],
            {"modelo": "AB1", "cor": "Champagne", "fornecedor": "DT Luggage"},
        ),
        "Produto X - Champagn",
    ),
    ((None, "Preto", [], None), ""),
    (
        (
            "Mala AVARIADO (DT - X1 - Y)",
            "",
            ["salvado"],
            {"modelo": "X1", "cor": "", "fornecedor": "dtluggage"},
        ),
        "Mala (Y)",
    ),
]


@pytest.mark.parametrize("args,esperado", CASOS_JS)
def test_titulo_limpo_igual_ao_da_tela(args, esperado):
    assert svc.titulo_limpo(*args) == esperado


# M-515: a regra da mala (só no Centro de custo Mala). Os mesmos casos da tela da aba Produtos 2
# (erp_local_tests/ui.cjs) e de Compras (apps/web/tests/importacao-titulo-limpo.cjs).
CASOS_MALA = json.loads(
    (Path(__file__).resolve().parents[1] / "erp_local_tests" / "titulo_mala_casos.json").read_text(
        encoding="utf-8"
    )
)


@pytest.mark.parametrize("caso", CASOS_MALA, ids=[c["codigo"] for c in CASOS_MALA])
def test_m515_titulo_da_mala_igual_ao_da_tela(caso):
    args = (caso["nome"], caso["cor"], caso["condicoes"], caso["china"])
    assert svc.titulo_limpo(*args) == caso["hoje"]
    assert svc.titulo_limpo(*args, caso["produto"]) == caso["esperado"]
    # Fora do centro Mala, ou sem o produto: a Descrição de hoje.
    for produto in (None, {}, "Mala", {**caso["produto"], "centro": "Celular"}):
        assert svc.titulo_limpo(*args, produto) == caso["hoje"]


@pytest_asyncio.fixture
async def variantes(db: AsyncSession):
    """A tabela que a `produto_regras.lista` lê (a margem herdada); na produção vem da migration,
    aqui é criada vazia, como em test_importacao_estoque_m270.py. Sem ela o Centro de custo não é
    lido e a Descrição fica a de hoje."""
    from sqlalchemy import text

    from tests.conftest import TEST_SCHEMA

    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.commit()


@pytest.mark.asyncio
async def test_m515_descricao_da_mala_na_lista(
    db, client, auth_as, erp, cena, variantes, monkeypatch
):
    """Mala com Produto modelo e Centro de custo Mala: a Descrição sai sem o modelo, sem o
    parêntese do fornecedor e sem o "dt"; o Nome não muda. Sem o centro e o celular: como hoje."""
    from sqlalchemy import select

    def tipo(chave):
        return select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == chave)

    mala = CentroCusto(nome="Mala")
    db.add(mala)
    await db.flush()
    modelo = await db.scalar(tipo(CHAVE_MODELO))
    arco, executivo = (
        ProdutoCadastro(tipo_id=modelo, nome=n, centro_custo_id=mala.id)
        for n in ("P2 Arco", "ME2 Executivo")
    )
    roxo = ProdutoCadastro(tipo_id=await db.scalar(tipo(CHAVE_COR)), nome="Roxo Escuro")
    db.add_all([arco, executivo, roxo])
    await db.flush()
    preto = await db.scalar(select(ProdutoCadastro.id).where(ProdutoCadastro.nome == "Preto"))
    db.add_all(
        [
            ProdutoRegra(
                sku_base="b072.14",
                cor_id=roxo.id,
                produto_modelo_id=arco.id,
                centro_custo_id=mala.id,
            ),
            ProdutoRegra(
                sku_base="b117.20",
                cor_id=preto,
                produto_modelo_id=executivo.id,
                centro_custo_id=mala.id,
            ),
            ProdutoRegra(sku_base="b072.16", cor_id=roxo.id, produto_modelo_id=arco.id),
        ]
    )
    nomes = {
        "b072.14": "Mala Arco P2 tamanho 14 - Roxo Escuro (DT - PPDT804 - DT07)",
        "b072.16": "Mala Arco P2 tamanho 16 - Roxo Escuro (DT - PPDT804 - DT07)",
        "b117.20": "Mala dt Executivo ME2 tamanho 20 - Preto (LAP-DT2588 - Black - Trava Tripla) "
        "tamanho 20",
    }
    for sku, nome in nomes.items():
        erp.command("criar-" + sku, "product.create", {"sku": sku, "name": nome, "kind": "simple"})
        db.add(
            Product(
                user_id=cena.admin.id,
                sku=sku,
                name=nome,
                stock=1,
                reserved_stock=0,
                min_stock=0,
                situacao="A",
                formato="S",
            )
        )
    await db.commit()
    auth_as(cena.admin)
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    linhas = {x["sku"]: x for x in r.json()["data"]}
    # M-639: a Descrição é o nome gravado, inteiro, na mala com Produto modelo e no celular com
    # cor; a regra da mala (M-515) fica só no título limpo que vai à parte para a busca.
    assert {s: linhas[s]["descricao"] for s in nomes} == nomes
    assert linhas["z2825"]["descricao"] == "Uranyx A17 Pro Max 8.256 - Preto AVULSO SALVADO"
    assert {s: linhas[s]["titulo_limpo"] for s in nomes} == {
        "b072.14": "Mala tamanho 14",
        "b117.20": "Mala tamanho 20 (Trava Tripla)",
        # Sem o Centro de custo Mala: o título de antes.
        "b072.16": "Mala Arco P2 tamanho 16 (DT - PPDT804 - DT07)",
    }
    assert {s: linhas[s]["nome"] for s in nomes} == nomes
    assert linhas["b072.14"]["produto_modelo"] == "P2 Arco"
    assert linhas["z2825"]["titulo_limpo"] == "Uranyx A17 Pro Max 8.256 SALVADO"
    # M-626: o Centro de custo vai na resposta, o mesmo que a Descrição usou (o escolhido).
    assert (linhas["b072.14"]["centro_custo"], linhas["b117.20"]["centro_custo"]) == (
        "Mala",
        "Mala",
    )
    assert all(
        x["centro_custo"] is None or isinstance(x["centro_custo"], str) for x in linhas.values()
    )
    # O Centro de custo não lido (erro): a lista sai, com a Descrição de hoje.
    from app.services import importacao_estoque

    async def falha(*_a, **_k):
        raise RuntimeError("centro")

    monkeypatch.setattr(importacao_estoque, "centros_de_custo", falha)
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    linhas = {x["sku"]: x for x in r.json()["data"]}
    assert linhas["b072.14"]["descricao"] == nomes["b072.14"]
    assert linhas["b072.14"]["titulo_limpo"] == "Mala Arco P2 tamanho 14 (DT - PPDT804 - DT07)"
    # M-626: sem o centro lido, null em todos (nunca um valor inventado).
    assert all(x["centro_custo"] is None for x in linhas.values())


@pytest.mark.asyncio
async def test_m639_kit_de_malas_descricao_gravada_e_titulo_limpo_de_kit(
    db, client, auth_as, erp, cena, variantes
):
    """M-639: o kit de malas (kind "kit" no ERP) mostra o nome gravado; o título limpo, só para a
    busca, continua o de kit ("Kit Malas tamanho …") e o da mala simples ("Mala tamanho …")."""
    from sqlalchemy import select

    mala = CentroCusto(nome="Mala")
    db.add(mala)
    await db.flush()
    tipo = await db.scalar(
        select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == CHAVE_MODELO)
    )
    listrada = ProdutoCadastro(tipo_id=tipo, nome="P1 Brilho Listrada", centro_custo_id=mala.id)
    db.add(listrada)
    await db.flush()
    preto = await db.scalar(select(ProdutoCadastro.id).where(ProdutoCadastro.nome == "Preto"))
    db.add_all(
        ProdutoRegra(
            sku_base=b, cor_id=preto, produto_modelo_id=listrada.id, centro_custo_id=mala.id
        )
        for b in ("b064.14", "b064.14.24")
    )
    nomes = {
        "b064.14.pi": "Mala Brilho Listrada P1 tamanho 14 - Preto",
        "b064.14.24.pi": "Mala Brilho Listrada P1 tamanho 14.24 - Preto",
    }
    erp.command(
        "criar-b064.14.pi",
        "product.create",
        {"sku": "b064.14.pi", "name": nomes["b064.14.pi"], "kind": "simple"},
    )
    erp.command(
        "criar-b064.14.24.pi",
        "product.create",
        {
            "sku": "b064.14.24.pi",
            "name": nomes["b064.14.24.pi"],
            "kind": "kit",
            "components": [{"sku": "b064.14.pi", "quantity": "1"}],
        },
    )
    for sku, nome in nomes.items():
        db.add(
            Product(
                user_id=cena.admin.id,
                sku=sku,
                name=nome,
                stock=1,
                reserved_stock=0,
                min_stock=0,
                situacao="A",
                formato="S",
            )
        )
    await db.commit()
    auth_as(cena.admin)
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    linhas = {x["sku"]: x for x in r.json()["data"]}
    assert {s: linhas[s]["descricao"] for s in nomes} == nomes
    assert {s: linhas[s]["titulo_limpo"] for s in nomes} == {
        "b064.14.pi": "Mala tamanho 14",
        "b064.14.24.pi": "Kit Malas tamanho 14.24",
    }


@pytest.mark.asyncio
async def test_m643_cor_produto_modelo_e_fabricante_na_linha(db, client, auth_as, erp, cena):
    """M-643: cada linha traz a Cor, o Produto modelo e o Produto modelo fabricante do cadastro
    (os da lista Produtos), para a busca da tela; a Descrição não muda com eles."""
    from sqlalchemy import select, update

    def tipo(chave):
        return select(ProdutoCadastroTipo.id).where(ProdutoCadastroTipo.chave == chave)

    mala = CentroCusto(nome="Mala")
    db.add(mala)
    await db.flush()
    m2 = ProdutoCadastro(
        tipo_id=await db.scalar(tipo(CHAVE_MODELO)), nome="M2 Lisa", centro_custo_id=mala.id
    )
    branco = ProdutoCadastro(tipo_id=await db.scalar(tipo(CHAVE_COR)), nome="Branco")
    db.add_all([m2, branco])
    await db.flush()
    db.add(ProdutoRegra(sku_base="b001.24", cor_id=branco.id, produto_modelo_id=m2.id))
    nome = "Mala Lisa M2 tamanho 24 - Branco (DT - DTLG014 - DT16)"
    db.add(
        Product(
            user_id=cena.admin.id,
            sku="b001.24",
            name=nome,
            stock=1,
            reserved_stock=0,
            min_stock=0,
            situacao="A",
            formato="S",
        )
    )
    await db.commit()
    auth_as(cena.admin)
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    antes = {x["sku"]: (x["descricao"], x["titulo_limpo"]) for x in r.json()["data"]}

    # O Produto modelo fabricante digitado no cadastro (M-250).
    await db.execute(
        update(ProdutoRegra)
        .where(ProdutoRegra.sku_base == "b001.24")
        .values(produto_modelo_fabricante="DT - DTLG014 - DT16")
    )
    await db.commit()
    r = await _pegar(client, "", de=DIA, ate=DIA)
    assert r.status_code == 200, r.text
    linhas = {x["sku"]: x for x in r.json()["data"]}
    assert all(set(x) == CAMPOS for x in linhas.values())

    def campos(sku):
        return tuple(linhas[sku][c] for c in ("cor", "produto_modelo", "produto_modelo_fabricante"))

    assert campos("b001.24") == ("Branco", "M2 Lisa", "DT - DTLG014 - DT16")
    assert linhas["b001.24"]["nome"] == nome
    assert campos("z2825") == ("Preto", "A17", "")
    # Sem cadastro: vazio.
    assert linhas["b009.pi"]["produto_modelo_fabricante"] == ""
    # A Descrição (e o título da busca) é a mesma de antes do Produto modelo fabricante.
    assert {s: (x["descricao"], x["titulo_limpo"]) for s, x in linhas.items()} == antes
    assert linhas["b001.24"]["descricao"] == nome  # M-639: o nome gravado


def test_periodo_e_hora_com_fuso():
    assert svc.periodo("2026-11-02", "2026-12-01") == (date(2026, 11, 2), date(2026, 12, 1))
    assert svc.periodo("2026-12-01", "2026-12-01") == (date(2026, 12, 1), date(2026, 12, 1))
    for de, ate in (("", ""), ("2026-13-01", "2026-12-01"), ("2026-12-02", "2026-12-01")):
        assert svc.periodo(de, ate) is None
    assert svc._iso(datetime(2026, 12, 2, 2, 30, tzinfo=UTC)) == "2026-12-01T23:30:00-03:00"


# --------------------------------------------------------------- item 4: a leitura do espelho


@pytest.mark.asyncio
async def test_a_leitura_das_manuais_no_postgres_liga_no_erp(db, erp, cena):
    """MANUALS_SQL (bling_mirror) no Postgres de verdade: só as com status ok lançadas nas
    últimas 24 h, entradas e saídas, com quem, observação e as horas com fuso; e o espelho liga
    cada uma ao lançamento que ela fez (E3 / S7), uma vez só."""
    from sqlalchemy import text

    from app.models import EstoqueEntrada, EstoqueSaida
    from tests.conftest import TEST_SCHEMA

    agora = datetime.now(UTC)
    base = {
        "bling_product_id": 201,
        "criado_por": cena.admin.id,
        "criado_por_nome": "harry potter",
    }
    db.add_all(
        [
            EstoqueEntrada(
                numero=3,
                idem_key="e3-" + uuid.uuid4().hex,
                sku="a001.ci",
                quantidade=10,
                observacao="compra",
                status="ok",
                tentativa_at=agora - timedelta(minutes=5),
                lancada_at=agora - timedelta(minutes=4),
                **base,
            ),
            EstoqueEntrada(
                numero=4,
                idem_key="e4-" + uuid.uuid4().hex,
                sku="a001.ci",
                quantidade=1,
                status="ok",
                tentativa_at=agora - timedelta(hours=26),
                lancada_at=agora - timedelta(hours=25),
                **base,
            ),
            EstoqueEntrada(
                numero=5,
                idem_key="e5-" + uuid.uuid4().hex,
                sku="a001.ci",
                quantidade=1,
                status="falhou",
                tentativa_at=agora,
                **base,
            ),
            EstoqueSaida(
                numero=7,
                idem_key="s7-" + uuid.uuid4().hex,
                sku="a001.ci",
                quantidade=2,
                observacao=None,
                status="ok",
                tentativa_at=agora - timedelta(minutes=3),
                lancada_at=agora - timedelta(minutes=3),
                **base,
            ),
        ]
    )
    await db.commit()
    sql = bling_mirror.MANUALS_SQL.replace("davinci.", f'"{TEST_SCHEMA}".')
    lidas = (await db.execute(text(sql))).scalar_one()
    lidas = json.loads(lidas) if isinstance(lidas, str) else lidas
    lados = {lado["number"]: lado for lado in bling_mirror._manual_sides(lidas, agora)}
    assert sorted(lados) == ["E3", "S7"]
    e3, s7 = lados["E3"], lados["S7"]
    assert (e3["sign"], int(e3["units"]), e3["note"], e3["who"], e3["bling_id"]) == (
        1,
        10,
        "compra",
        "harry potter",
        "201",
    )
    assert (s7["sign"], int(s7["units"]), s7["note"], s7["source"]) == (-1, 2, "", "saida")
    # De 2 min antes da tentativa a 30 depois do lançamento, em UTC, seja qual for o fuso lido.
    assert (e3["first"], e3["moment"], e3["last"]) == (
        agora - timedelta(minutes=7),
        agora - timedelta(minutes=4),
        agora + timedelta(minutes=26),
    )
    # O espelho: a001.ci com o id 201 no Bling; +10 e -2 vistos agora.
    with erp.connection() as banco:
        banco.execute(
            "INSERT OR REPLACE INTO catalog_origin VALUES ('a001.ci',?)",
            (json.dumps({"bling_product_id": "201"}),),
        )
        banco.commit()
    entrada = lancar(erp, "a001.ci", 10, agora - timedelta(minutes=3))
    saida = lancar(erp, "a001.ci", -2, agora - timedelta(minutes=2))
    for vez in (1, 2):
        assert bling_mirror.manuals(erp, lambda _sql: lidas) == {"links": 2 if vez == 1 else 0}
    with erp.connection() as banco:
        feitas = sorted(
            tuple(r)
            for r in banco.execute(
                "SELECT movement_id,number,quantity,source,note,who FROM movement_orders"
            )
        )
    assert feitas == [
        (entrada, "E3", "10", "entrada", "compra", "harry potter"),
        (saida, "S7", "2", "saida", "", "harry potter"),
    ]
    # A migration da saída não rodou: a conferência da tabela e a leitura só das entradas (o
    # espelho usa as duas só quando MANUALS_SQL falha), no Postgres de verdade.
    no_teste = f'"{TEST_SCHEMA}".'
    falta = bling_mirror.EXITS_MISSING_SQL.replace("davinci.", no_teste)
    assert (await db.execute(text(falta))).scalar_one() is False
    sumida = bling_mirror.EXITS_MISSING_SQL.replace("davinci.", '"sem_este_schema".')
    assert (await db.execute(text(sumida))).scalar_one() is True
    so = (
        await db.execute(text(bling_mirror.ENTRIES_SQL.replace("davinci.", no_teste)))
    ).scalar_one()
    so = json.loads(so) if isinstance(so, str) else so
    assert [lado["number"] for lado in bling_mirror._manual_sides(so, agora)] == ["E3"]
