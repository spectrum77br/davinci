"""M-816 (12/12/2026) — Pedidos: o Corte por dia dos pedidos a enviar (`services/pedido_cortes.py`,
`routers/pedido_cortes.py`), a base do filtro Corte da barra (M-817). Só leitura, só banco: nada
destes testes sai daqui.

O relógio é fixo: 12/12/2026 11:00 em Brasília (14:00 UTC).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import BlingOrder, NfEtiquetaArquivo, StoreInfo, UserRole
from app.routers import pedido_expedicao
from app.services import erp_acesso
from app.services import pedido_cortes as svc

ROTA = "/api/pedidos-venda/cortes"
AGORA = datetime(2026, 12, 12, 14, 0, tzinfo=UTC)  # 12/12 11:00 em Brasília
HOJE = "2026-12-12"
VER = {"erp_pedidos": {"view": True, "edit": False, "delete": False}}
ESTOQUE = {"controle_estoque": {"view": True, "edit": True, "delete": False}}
LOJA_A, LOJA_B = "9201", "9202"


def brt(dia: int, hora: int, minuto: int = 0, mes: int = 12) -> datetime:
    """Uma hora de Brasília (UTC-3) em 2026, como o banco a guarda (UTC)."""
    return datetime(2026, mes, dia, hora, minuto, tzinfo=UTC) + timedelta(hours=3)


@pytest.fixture(autouse=True)
def relogio(monkeypatch):
    """O relógio fixo e a guarda vazia a cada teste."""
    svc.esquecer()
    monkeypatch.setattr(svc, "_agora", lambda: AGORA)
    yield
    svc.esquecer()


@pytest.fixture
async def harry(make_user, auth_as, monkeypatch):
    """Administrador liberado no ERP: vê o Pedidos inteiro."""
    u = await make_user(role=UserRole.ADMIN, email="harry-cortes@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    return u


@pytest.fixture
def pessoa_de(db, make_user):
    async def _f(*, stock_tags=None, sales_teams=None, **kwargs):
        u = await make_user(**kwargs)
        u.stock_tags, u.sales_teams = stock_tags or [], sales_teams or []
        await db.commit()
        return u

    return _f


def pedido(bling_id, numero, prazos, *, situacao="6", loja=LOJA_A, codigos=None):
    """As linhas do pedido (uma por item), com o prazo de cada item na ordem de `item_index`.
    Entram no banco do último item para o primeiro: a ordem vem do `item_index`, não da gravação."""
    codigos = codigos or ["a001.pi"] * len(prazos)
    return [
        BlingOrder(
            bling_id=bling_id,
            numero=numero,
            loja=loja,
            item_codigo=codigo,
            item_index=i,
            situacao=situacao,
            marketplace_ship_deadline=prazo,
        )
        for i, (prazo, codigo) in reversed(list(enumerate(zip(prazos, codigos, strict=True))))
    ]


@pytest.fixture
async def cenario(db):
    """Os pedidos do exemplo (relógio: 12/12 11:00 em Brasília).

    hoje 12/12   400001 Em aberto, prazo 22:00 de Brasília (01:00 UTC de 13/12) (.pi)
    13/12        400002 Em aberto (.pi)
    15/12        400008 Em aberto, 2 itens: 1º prazo 15/12, 2º prazo 13/12 (.pi)
    16/12        400009 Em aberto, 2 itens: 1º sem prazo, 2º prazo 16/12 (.pi)
    14/12        400005 Enviado Etiqueta (83965) (.sp)
    atrasados    400003 Em aberto, prazo 01/12 (11 dias atrás) (mala, loja B)
                 400004 Em digitação (21), prazo ontem 11/12 (.pi)
    sem corte    400007 Em aberto, sem prazo (.pi)
    fora         400006 Em andamento (15), 400010 Cancelado (12), 400011 Aguardando cancelamento
                 (83955): prazo de hoje
    """
    db.add_all(
        [
            *pedido(1, "400001", [brt(12, 22)]),
            *pedido(2, "400002", [brt(13, 15)]),
            *pedido(3, "400003", [brt(1, 10)], loja=LOJA_B, codigos=["b007.20"]),
            *pedido(4, "400004", [brt(11, 15)], situacao="21"),
            *pedido(5, "400005", [brt(14, 12)], situacao="83965", codigos=["a001.sp"]),
            *pedido(6, "400006", [brt(12, 15)], situacao="15"),
            *pedido(7, "400007", [None]),
            *pedido(8, "400008", [brt(15, 12), brt(13, 12)]),
            *pedido(9, "400009", [None, brt(16, 9)]),
            *pedido(10, "400010", [brt(12, 15)], situacao="12"),
            *pedido(11, "400011", [brt(12, 15)], situacao="83955"),
        ]
    )
    await db.commit()


TODOS = {
    "2026-12-01": ["400003"],
    "2026-12-11": ["400004"],
    "2026-12-12": ["400001"],
    "2026-12-13": ["400002"],
    "2026-12-14": ["400005"],
    "2026-12-15": ["400008"],
    "2026-12-16": ["400009"],
}


def dias(r) -> tuple[dict[str, list[str]], list[str]]:
    """({dia: números}, sem_corte) da resposta, conferindo o formato."""
    assert r.status_code == 200, r.text
    d = r.json()
    assert set(d) == {"lido_em", "hoje", "dias", "sem_corte"}
    assert [x["dia"] for x in d["dias"]] == sorted(x["dia"] for x in d["dias"]), "dias em ordem"
    for x in [*d["dias"], d["sem_corte"]]:
        assert x["pedidos"] == len(x["numeros"]), "a contagem é a da lista de números"
    vistos = [n for x in [*d["dias"], d["sem_corte"]] for n in x["numeros"]]
    assert len(vistos) == len(set(vistos)), "cada pedido em um lugar só"
    return {x["dia"]: x["numeros"] for x in d["dias"]}, d["sem_corte"]["numeros"]


def test_a_enviar_e_o_mesmo_da_expedicao():
    assert svc.A_ENVIAR == pedido_expedicao._A_ENVIAR == {"6", "21", "83965"}


def test_o_dia_e_o_de_brasilia():
    # A venda das 22h de Brasília já é o dia seguinte em UTC: o dia é o de Brasília.
    as_22 = brt(12, 22)
    assert as_22.date().day == 13, "em UTC já virou"
    assert svc.dia_de_brasilia(as_22).isoformat() == "2026-12-12"
    assert svc.dia_de_brasilia(brt(12, 23, 59)).isoformat() == "2026-12-12"
    assert svc.dia_de_brasilia(brt(13, 0, 0)).isoformat() == "2026-12-13"
    # Hora sem fuso (não acontece com o banco): lida como UTC.
    assert svc.dia_de_brasilia(datetime(2026, 12, 13, 1, 0)).isoformat() == "2026-12-12"


async def test_o_administrador_ve_todos_os_dias(client, db, cenario, harry):
    r = await client.get(ROTA)
    por_dia, sem = dias(r)
    assert por_dia == TODOS
    assert sem == ["400007"]
    d = r.json()
    assert d["hoje"] == HOJE and d["lido_em"] == AGORA.isoformat()
    # A venda das 22h de Brasília (01:00 UTC de 13/12) é de hoje, 12/12.
    assert por_dia[HOJE] == ["400001"]
    # O atrasado antigo (11 dias) entra: sem o limite de 2 dias da previsão.
    assert por_dia["2026-12-01"] == ["400003"]
    # Em digitação e o 83965 entram; Em andamento, Cancelado e Aguardando cancelamento não.
    assert por_dia["2026-12-11"] == ["400004"] and por_dia["2026-12-14"] == ["400005"]
    vistos = {n for ns in por_dia.values() for n in ns} | set(sem)
    assert not vistos & {"400006", "400010", "400011"}
    # Dois itens com prazos diferentes: o do 1º item (15/12), não o menor (13/12); sem prazo no 1º,
    # o do 2º.
    assert "400008" in por_dia["2026-12-15"] and "400008" not in por_dia["2026-12-13"]
    assert por_dia["2026-12-16"] == ["400009"]


async def test_o_mesmo_dia_da_expedicao_para_os_mesmos_pedidos(client, db, cenario, harry):
    por_dia, sem = dias(await client.get(ROTA))
    do_corte = {n: dia for dia, ns in por_dia.items() for n in ns}
    numeros = [f"4000{i:02d}" for i in range(1, 12)]
    r = await client.post("/api/pedidos-venda/expedicao", json={"numeros": numeros})
    assert r.status_code == 200, r.text
    exp = r.json()["pedidos"]
    da_expedicao = {
        n: svc.dia_de_brasilia(datetime.fromisoformat(x["corte"])).isoformat()
        for n, x in exp.items()
        if x["corte"] and x["a_enviar"]
    }
    assert da_expedicao == do_corte
    # O sem corte da /cortes é o pedido a enviar sem `corte` lá; o "a enviar" é o mesmo.
    assert sem == ["400007"] and "400007" not in exp
    assert {n for n, x in exp.items() if x["a_enviar"]} == set(do_corte)


async def test_so_leitura(client, db, cenario, harry):
    async def retrato():
        return [
            (await db.execute(select(func.count()).select_from(m))).scalar_one()
            for m in (BlingOrder, NfEtiquetaArquivo)
        ]

    antes = await retrato()
    assert (await client.get(ROTA)).status_code == 200
    assert await retrato() == antes
    assert (await client.post(ROTA, json={})).status_code == 405


async def test_cerca_de_tag(client, db, cenario, pessoa_de, auth_as):
    # Quem consulta pelos grupos (erp_pedidos), tag .pi: só os pedidos com item .pi.
    auth_as(await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"]))
    por_dia, sem = dias(await client.get(ROTA))
    assert por_dia == {
        "2026-12-11": ["400004"],
        "2026-12-12": ["400001"],
        "2026-12-13": ["400002"],
        "2026-12-15": ["400008"],
        "2026-12-16": ["400009"],
    }
    assert sem == ["400007"]
    # Tag mala: só o atrasado antigo da mala.
    auth_as(await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala"]))
    assert dias(await client.get(ROTA)) == ({"2026-12-01": ["400003"]}, [])
    # O gerente de etiquetas vê todas as tags.
    gerente = await pessoa_de(
        role=UserRole.USER, permissions={**VER, "controle_estoque_pedidos_todas_tags": True}
    )
    auth_as(gerente)
    assert dias(await client.get(ROTA)) == (TODOS, ["400007"])


async def test_o_codigo_dv_aparece_para_quem_tem_a_tag_dele(client, db, pessoa_de, auth_as):
    """M-949: o Corte usa a mesma cerca da lista. Quem tem .dv vê o código .dv puro e a mala .dv;
    quem tem .cd vê a mala."""
    db.add_all(
        [
            *pedido(31, "400831", [brt(13, 12)], codigos=["dg900.dv"]),
            *pedido(32, "400832", [brt(13, 12)], codigos=["b007.dv"]),
            *pedido(33, "400833", [brt(13, 12)], codigos=["a001.pi"]),
        ]
    )
    await db.commit()
    for tags, vistos in ((["dv"], ["400831", "400832"]), (["cd"], ["400832"])):
        svc.esquecer()
        auth_as(await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=tags))
        por_dia, _sem = dias(await client.get(ROTA))
        assert sorted(n for ns in por_dia.values() for n in ns) == vistos, tags


async def test_pedido_dividido_entre_armazens_aparece_para_os_dois(
    client, db, pessoa_de, auth_as
):
    db.add_all(
        [
            *pedido(21, "400800", [brt(13, 12), None], codigos=["a001.pi", "b007.20"]),
            *pedido(22, "400801", [brt(13, 12)], codigos=["a001.sp"]),
        ]
    )
    await db.commit()
    for tags, esperado in ((["pi"], ["400800"]), (["mala"], ["400800"]), (["sp"], ["400801"])):
        auth_as(await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=tags))
        svc.esquecer()
        assert dias(await client.get(ROTA))[0] == {"2026-12-13": esperado}, tags


async def test_cerca_de_equipe(client, db, cenario, harry, pessoa_de, auth_as):
    db.add_all(
        [
            StoreInfo(
                user_id=harry.id, platform="ml", account_name="conta-a",
                bling_store_id=LOJA_A, sales_team=101,
            ),
            StoreInfo(
                user_id=harry.id, platform="shopee", account_name="conta-b",
                bling_store_id=LOJA_B, sales_team=102,
            ),
        ]
    )
    await db.commit()
    todas = {**VER, "controle_estoque_pedidos_todas_tags": True}
    auth_as(await pessoa_de(role=UserRole.USER, permissions=todas, sales_teams=[102]))
    assert dias(await client.get(ROTA)) == ({"2026-12-01": ["400003"]}, [])
    # Equipe e tag juntas: só o que é das duas (a loja A com .pi).
    auth_as(
        await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala"], sales_teams=[101])
    )
    assert dias(await client.get(ROTA)) == ({}, [])
    auth_as(
        await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"], sales_teams=[101])
    )
    assert dias(await client.get(ROTA))[0]["2026-12-12"] == ["400001"]


async def test_o_armazem_travado_so_conta_o_que_a_lista_dele_mostra(
    client, db, cenario, pessoa_de, auth_as
):
    """O pessoal de armazém travado lê só Em aberto, Em digitação e Em andamento (6, 21 e 15): o
    83965 nunca aparece na lista dele, então também não entra no Corte (o número bate)."""
    sp = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=["sp"])
    assert erp_acesso.situacoes_do_armazem(sp) == (6, 21, 15), "é o armazém travado"
    auth_as(sp)
    assert dias(await client.get(ROTA)) == ({}, []), "o 400005 é 83965"
    # Quem consulta pelos grupos com a mesma tag vê o 83965 (a lista dele mostra todas).
    auth_as(await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["sp"]))
    assert dias(await client.get(ROTA)) == ({"2026-12-14": ["400005"]}, [])
    # O armazém .pi segue com o Em aberto e o Em digitação dele.
    auth_as(await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=["pi"]))
    por_dia, sem = dias(await client.get(ROTA))
    assert por_dia["2026-12-11"] == ["400004"] and sem == ["400007"]
    # Com o Layout liberado pela chave por pessoa, ele deixa de ser travado: vê o 83965.
    livre = await pessoa_de(
        role=UserRole.USER,
        permissions={**ESTOQUE, erp_acesso.LAYOUT_LIBERADO: True},
        stock_tags=["sp"],
    )
    assert erp_acesso.situacoes_do_armazem(livre) is None
    auth_as(livre)
    assert dias(await client.get(ROTA)) == ({"2026-12-14": ["400005"]}, [])


async def test_sem_tag_recebe_vazio_e_nao_403(client, db, cenario, pessoa_de, auth_as, monkeypatch):
    """A cerca da /expedicao responde 403 no_stock_tag a quem não tem tag de estoque; aqui quem
    passou pela porta nunca vê erro por causa da cerca: a resposta vazia."""
    sem_tag = await pessoa_de(role=UserRole.USER, permissions=VER)
    # Pela porta de hoje ele nem entra; o caso é a porta mudar (ou a tag sair com a aba aberta).
    monkeypatch.setattr(erp_acesso, "ve_pedidos", lambda u: True)
    auth_as(sem_tag)
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "lido_em": AGORA.isoformat(),
        "hoje": HOJE,
        "dias": [],
        "sem_corte": {"pedidos": 0, "numeros": []},
    }
    # A /expedicao, com a mesma pessoa, recusa (a diferença é de propósito).
    r = await client.post("/api/pedidos-venda/expedicao", json={"numeros": ["400001"]})
    assert r.status_code == 403
    # Uma tag que não é de estoque é o mesmo que nenhuma: vazio.
    auth_as(await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["xx"]))
    assert dias(await client.get(ROTA)) == ({}, [])


async def test_grupo_sem_a_coluna_corte_recebe_sem_dias(client, db, cenario, pessoa_de, auth_as):
    pessoa = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pessoa)
    assert dias(await client.get(ROTA))[0]["2026-12-12"] == ["400001"]
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["corte"], "sem_layout": False}}
    await db.commit()
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "lido_em": AGORA.isoformat(),
        "hoje": HOJE,
        "dias": [],
        "sem_corte": {"pedidos": 0, "numeros": []},
    }
    # Outra coluna fechada não mexe no Corte.
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["cliente", "total"], "sem_layout": True}}
    await db.commit()
    assert dias(await client.get(ROTA))[0]["2026-12-12"] == ["400001"]
    # O armazém travado tem o Corte entre as colunas de trabalho; o grupo dele pode fechar.
    travado = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=["pi"])
    auth_as(travado)
    assert dias(await client.get(ROTA))[0]["2026-12-12"] == ["400001"]
    travado.colunas_grupo = {"pedidos": {"ocultas": ["corte"], "sem_layout": False}}
    await db.commit()
    assert dias(await client.get(ROTA)) == ({}, [])


async def test_a_guarda_de_60s_nao_entrega_a_lista_de_uma_pessoa_a_outra(
    client, db, cenario, harry, pessoa_de, auth_as, monkeypatch
):
    leituras = []
    ler = svc.ler

    async def contando(session, agora):
        leituras.append(agora)
        return await ler(session, agora)

    monkeypatch.setattr(svc, "ler", contando)
    pi = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    mala = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala"])
    so_mala = ({"2026-12-01": ["400003"]}, [])

    for ordem in ((harry, pi, mala), (mala, harry, pi), (pi, mala, harry)):
        svc.esquecer()
        for u in (*ordem, *ordem):
            auth_as(u)
            por_dia, sem = dias(await client.get(ROTA))
            if u is harry:
                assert (por_dia, sem) == (TODOS, ["400007"])
            elif u is mala:
                assert (por_dia, sem) == so_mala
            else:
                assert "400003" not in str(por_dia) and por_dia[HOJE] == ["400001"]
    assert len(leituras) == 3, "uma leitura do banco por rodada: as outras 5 saíram da guarda"

    # Dentro dos 60 s a guarda vale (o pedido novo ainda não aparece); depois, lê de novo.
    db.add_all(pedido(30, "400900", [brt(13, 9)], loja=LOJA_B, codigos=["b007.20"]))
    await db.commit()
    auth_as(mala)
    assert dias(await client.get(ROTA)) == so_mala
    relogio = {"t": svc._relogio.monotonic()}
    monkeypatch.setattr(svc._relogio, "monotonic", lambda: relogio["t"])
    relogio["t"] += svc.GUARDA_S - 1
    assert dias(await client.get(ROTA)) == so_mala
    relogio["t"] += 2
    assert dias(await client.get(ROTA))[0] == {"2026-12-01": ["400003"], "2026-12-13": ["400900"]}
    assert len(leituras) == 4

    # A guarda não atravessa a meia-noite de Brasília: o "hoje" anda na hora.
    auth_as(harry)
    monkeypatch.setattr(svc, "_agora", lambda: brt(13, 0, 1))
    d = (await client.get(ROTA)).json()
    assert d["hoje"] == "2026-12-13" and len(leituras) == 5
    assert d["lido_em"] == brt(13, 0, 1).isoformat()


async def test_sem_permissao_e_403(client, db, cenario, pessoa_de, auth_as):
    casos = (
        # Administrador fora da lista do ERP.
        {"role": UserRole.ADMIN, "email": "fora-cortes@davinci-test.com"},
        # Sem a permissão do Pedidos nem o Controle de Estoque.
        {"role": UserRole.USER, "permissions": {}, "stock_tags": ["pi"]},
        # Com a permissão e sem tag de estoque (a porta da Pedidos já recusa).
        {"role": UserRole.USER, "permissions": VER},
    )
    for caso in casos:
        auth_as(await pessoa_de(**caso))
        r = await client.get(ROTA)
        assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}, caso
    auth_as(None)
    assert (await client.get(ROTA)).status_code == 401
