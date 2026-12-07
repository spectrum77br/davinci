"""M-552 (06/12/2026): Cadastros › Centro de custo — excluir vários de uma vez
(POST /api/centros-custo/excluir-varios, a peça da M-550).

Os testes do pedido que tocam o servidor, só no banco descartável (linhas "Teste CC", criadas e
apagadas aqui; nunca na produção):
(d) Celular + Teste CC 3: o "só conferir" diz "fixo, não pode sair" e "sem uso" e não apaga nada;
    a exclusão com os mesmos ids tira o Teste CC 3 e recusa o Celular; Celular, raízes, categorias
    de venda, Tabela de contas e Vendas ficam iguais;
(e) Teste CC 4 com um produto de teste no centro: "em uso em 1 produto com este centro na tela
    Estoque"; Excluir recusa e ele fica; sem o produto, sai;
(i) 1.001 ids (inexistentes e um livre) recusam tudo, sem apagar nada;
(j) quem não é administrador: a rota recusa os dois modos e nada sai.
E mais: as travas são as do DELETE de um só, em cada item (fixo antes do uso, mesmo sem uso; centro
novo marcado em Vendas com categoria de venda ou com conta na Conferência recusado; marcado sem
uso sai com a raiz vazia junto); ids que não existem são recusados com o motivo; a corrida (um
produto liga o centro entre a conferência e a exclusão) volta como "em uso" e nada daquele item
fica pela metade; o Histórico fica como o do DELETE (cada centro que sai, com quem excluiu; o "só
conferir" e o lote todo recusado não registram nada).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import (
    CentroCusto,
    ConferenciaShopeeConta,
    HistoricoAlteracao,
    HistoricoEvento,
    ProdutoRegra,
    Segment,
    UserRole,
)
from app.routers import centros_custo as rota
from app.security.jwt import issue_session_token
from app.services.excluir_varios import LIMITE, MOTIVO_LIMITE

pytestmark = pytest.mark.asyncio

ROTA = "/api/centros-custo"
LOTE = f"{ROTA}/excluir-varios"
VENDA = "/api/produto-cadastros/categorias-venda"
FIXO = "fixo, não pode sair"


@pytest.fixture
async def base(db):
    """Celular, Mala, Eletro (fixos, marcados em Vendas, com 2 categorias de venda cada) e o
    Catálogo antigo, como a 0514/0528 deixam."""
    raizes = {
        nome: Segment(name=nome, slug=slug, sort_order=i)
        for i, (nome, slug) in enumerate(
            (
                ("Celular", "celular"),
                ("Mala", "mala"),
                ("Eletro", "eletro"),
                ("Catálogo", "catalogo"),
            )
        )
    }
    db.add_all(raizes.values())
    await db.flush()
    for nome, raiz in raizes.items():
        for i in range(2):
            db.add(Segment(parent_id=raiz.id, name=f"{nome} {i + 1}", slug=f"t{i}", sort_order=i))
    ccs = {
        n: CentroCusto(nome=n, segment_id=raizes[n].id, fixo=True, tabela_precos=True)
        for n in ("Celular", "Eletro", "Mala")
    }
    db.add_all(ccs.values())
    await db.commit()
    return {"raiz": raizes, "cc": ccs}


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


def _logar(client, user) -> None:
    """Login de verdade (cookie), para o gatilho do Histórico gravar quem mudou."""
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _lote(client, ids, **extra) -> dict:
    r = await client.post(LOTE, json={"ids": [str(i) for i in ids], **extra})
    assert r.status_code == 200, r.text
    return r.json()


async def _incluir(client, nome: str) -> str:
    r = await client.post(ROTA, json={"nome": nome})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _lista(client) -> list[tuple[str, bool, str | None, bool]]:
    """A tela: (nome, fixo, Tabela de contas, Vendas) de cada centro."""
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    return [(c["nome"], c["fixo"], c["tabela_contas"], c["tabela_precos"]) for c in r.json()]


async def _segmentos(db) -> list[tuple[str, str | None]]:
    await db.commit()
    linhas = (
        await db.execute(
            select(Segment.name, Segment.parent_id).execution_options(populate_existing=True)
        )
    ).all()
    return sorted((n, str(p) if p else None) for n, p in linhas)


async def _historico_centros(db) -> list[HistoricoAlteracao]:
    await db.commit()
    return list(
        (
            await db.execute(
                select(HistoricoAlteracao).where(
                    HistoricoAlteracao.tabela == "centros_custo",
                    HistoricoAlteracao.operacao == "D",
                )
            )
        )
        .scalars()
        .all()
    )


# ================================================================ (d) Celular + Teste CC 3


async def test_d_conferir_nao_apaga_e_excluir_tira_o_livre_e_recusa_o_fixo(
    client, db, make_user, base
):
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    t3 = await _incluir(client, "Teste CC 3")
    cel = str(base["cc"]["Celular"].id)
    antes_lista = await _lista(client)
    antes_segmentos = await _segmentos(db)

    # 1ª chamada: a consulta (só conferir) com os dois ids. Nada sai, nada registra.
    conf = await _lote(client, [cel, t3], so_conferir=True)
    assert conf == {"detalhes": {cel: FIXO, t3: "sem uso"}, "recusados": []}
    assert await _lista(client) == antes_lista, "conferir nunca apaga"
    assert await _segmentos(db) == antes_segmentos
    assert await _historico_centros(db) == []
    eventos = (await db.execute(select(HistoricoEvento))).scalars().all()
    assert [e for e in eventos if e.rota == "/api/centros-custo/excluir-varios"] == []

    # 2ª: a exclusão com os mesmos ids. O Teste CC 3 sai; o Celular, recusado com o motivo.
    r = await _lote(client, [cel, t3])
    assert r == {
        "excluidos": [t3],
        "recusados": [{"id": cel, "nome": "Celular", "motivo": FIXO}],
        "notas": [],
    }
    assert await _lista(client) == [x for x in antes_lista if x[0] != "Teste CC 3"]
    assert ("Celular", True, "Contas Celular", True) in await _lista(client)
    assert await _segmentos(db) == antes_segmentos, "raízes e categorias de venda iguais"

    # O Histórico como o do DELETE de um só: a linha do centro que saiu, com quem excluiu.
    apagados = await _historico_centros(db)
    assert [x.antes["nome"] for x in apagados] == ["Teste CC 3"]
    assert {str(x.ator_id) for x in apagados} == {str(eu.id)}


async def test_fixos_recusados_mesmo_sem_uso_e_tudo_recusado_nao_registra(
    client, db, make_user, base
):
    _logar(client, await make_user(role=UserRole.ADMIN))
    ids = [str(base["cc"][n].id) for n in ("Celular", "Eletro", "Mala")]
    conf = await _lote(client, ids, so_conferir=True)
    assert conf == {"detalhes": dict.fromkeys(ids, FIXO), "recusados": []}
    r = await _lote(client, ids)
    assert r["excluidos"] == []
    assert [(x["nome"], x["motivo"]) for x in r["recusados"]] == [
        ("Celular", FIXO),
        ("Eletro", FIXO),
        ("Mala", FIXO),
    ]
    assert [n for n, *_ in await _lista(client)] == ["Celular", "Eletro", "Mala"]
    assert (await db.execute(select(HistoricoAlteracao))).scalars().all() == []
    eventos = (await db.execute(select(HistoricoEvento))).scalars().all()
    assert [e for e in eventos if e.rota == "/api/centros-custo/excluir-varios"] == []


# ================================================================ (e) Teste CC 4 em uso


async def test_e_em_uso_recusado_e_sem_o_uso_sai(client, db, make_user, auth_as, base):
    await _admin(make_user, auth_as)
    t4 = await _incluir(client, "Teste CC 4")
    db.add(ProdutoRegra(sku_base="tcc552", centro_custo_id=uuid.UUID(t4)))
    await db.commit()
    em_uso = "em uso em 1 produto com este centro na tela Estoque"

    conf = await _lote(client, [t4], so_conferir=True)
    assert conf == {"detalhes": {t4: em_uso}, "recusados": []}
    r = await _lote(client, [t4])
    assert r == {
        "excluidos": [],
        "recusados": [{"id": t4, "nome": "Teste CC 4", "motivo": em_uso}],
        "notas": [],
    }
    assert "Teste CC 4" in [n for n, *_ in await _lista(client)]
    # O mesmo uso do DELETE de um só (que segue com a frase de hoje).
    d = await client.delete(f"{ROTA}/{t4}")
    assert d.status_code == 409 and d.json()["detail"]["code"] == "centro_em_uso"

    # Sem o produto de teste: sem uso, sai.
    regra = (
        await db.execute(select(ProdutoRegra).where(ProdutoRegra.sku_base == "tcc552"))
    ).scalar_one()
    await db.delete(regra)
    await db.commit()
    assert (await _lote(client, [t4], so_conferir=True))["detalhes"] == {t4: "sem uso"}
    assert (await _lote(client, [t4]))["excluidos"] == [t4]
    assert "Teste CC 4" not in [n for n, *_ in await _lista(client)]


async def test_travas_por_item_num_lote_so(client, db, make_user, auth_as, base):
    """Num lote só: o fixo, o em uso, o livre, o que não existe e o que nem é id — cada um pelas
    travas dele; os outros seguem."""
    await _admin(make_user, auth_as)
    livre = await _incluir(client, "Teste CC 5")
    usado = await _incluir(client, "Teste CC 6")
    db.add(ProdutoRegra(sku_base="tcc552b", centro_custo_id=uuid.UUID(usado)))
    await db.commit()
    mala = str(base["cc"]["Mala"].id)
    sumido = str(uuid.uuid4())
    ids = [mala, usado, livre, sumido, "nao-e-id"]

    conf = await _lote(client, ids, so_conferir=True)
    assert conf["detalhes"] == {
        mala: FIXO,
        usado: "em uso em 1 produto com este centro na tela Estoque",
        livre: "sem uso",
    }
    assert conf["recusados"] == [
        {"id": sumido, "nome": sumido, "motivo": "Centro de custo não encontrado."},
        {"id": "nao-e-id", "nome": "nao-e-id", "motivo": "Não encontrado."},
    ]
    r = await _lote(client, ids)
    assert r["excluidos"] == [livre]
    assert {x["id"]: x["motivo"] for x in r["recusados"]} == {
        mala: FIXO,
        usado: "em uso em 1 produto com este centro na tela Estoque",
        sumido: "Centro de custo não encontrado.",
        "nao-e-id": "Não encontrado.",
    }
    assert [n for n, *_ in await _lista(client)] == ["Celular", "Eletro", "Mala", "Teste CC 6"]


# ================================================================ centro novo marcado em Vendas


async def test_marcado_em_vendas_sai_com_a_raiz_e_com_categoria_fica(
    client, db, make_user, auth_as, base
):
    await _admin(make_user, auth_as)
    t7 = await _incluir(client, "Teste CC 7")
    t8 = await _incluir(client, "Teste CC 8")
    for t in (t7, t8):
        r = await client.patch(f"{ROTA}/{t}/tabela-precos", json={"tabela_precos": True})
        assert r.status_code == 200, r.text
    r = await client.post(VENDA, json={"centro_custo_id": t8, "nome": "Pelúcias"})
    assert r.status_code == 201, r.text
    assert ("Teste CC 7", False, "Contas Teste CC 7", True) in await _lista(client)

    conf = await _lote(client, [t7, t8], so_conferir=True)
    assert conf["detalhes"] == {t7: "sem uso", t8: "em uso em 1 categoria de venda"}
    r = await _lote(client, [t7, t8])
    assert r["excluidos"] == [t7]
    assert [(x["nome"], x["motivo"]) for x in r["recusados"]] == [
        ("Teste CC 8", "em uso em 1 categoria de venda")
    ]
    nomes = [n for n, _p in await _segmentos(db)]
    assert "Teste CC 7" not in nomes, "a raiz vazia do marcado sai junto, como no DELETE"
    assert {"Teste CC 8", "Pelúcias"} <= set(nomes), "o recusado fica inteiro"
    assert ("Teste CC 8", False, "Contas Teste CC 8", True) in await _lista(client)


async def test_marcado_com_conta_na_conferencia_e_recusado(client, db, make_user, auth_as, base):
    await _admin(make_user, auth_as)
    t9 = await _incluir(client, "Teste CC 9")
    r = await client.patch(f"{ROTA}/{t9}/tabela-precos", json={"tabela_precos": True})
    raiz = r.json()["segment_id"]
    db.add(ConferenciaShopeeConta(plataforma="shopee", nome="Teste 552", grupo=raiz, ordem=0))
    await db.commit()
    conf = await _lote(client, [t9], so_conferir=True)
    assert conf["detalhes"] == {t9: "em uso na Conferência"}
    r = await _lote(client, [t9])
    assert r["recusados"] == [{"id": t9, "nome": "Teste CC 9", "motivo": "em uso na Conferência"}]
    assert ("Teste CC 9", False, "Contas Teste CC 9", True) in await _lista(client)


async def test_corrida_volta_em_uso_e_nada_do_item_fica_pela_metade(
    client, db, make_user, auth_as, base, monkeypatch
):
    """Um produto passa a usar o centro entre a conferência e a exclusão (aqui: a conferência é
    pulada): o FK segura, a raiz que já tinha saído volta (o item sai inteiro ou não sai) e o
    seguinte do lote sai normalmente."""
    await _admin(make_user, auth_as)
    t10 = await _incluir(client, "Teste CC 10")
    t11 = await _incluir(client, "Teste CC 11")
    r = await client.patch(f"{ROTA}/{t10}/tabela-precos", json={"tabela_precos": True})
    raiz = r.json()["segment_id"]
    db.add(ProdutoRegra(sku_base="tcc552c", centro_custo_id=uuid.UUID(t10)))
    await db.commit()

    async def sem_trava(*_a, **_k):
        return None

    monkeypatch.setattr(rota, "_trava_lote", sem_trava)
    r = await _lote(client, [t10, t11])
    assert r["excluidos"] == [t11]
    assert r["recusados"] == [{"id": t10, "nome": "Teste CC 10", "motivo": rota.MOTIVO_USO_AGORA}]
    centro = (
        await db.execute(
            select(CentroCusto)
            .where(CentroCusto.id == uuid.UUID(t10))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert (str(centro.segment_id), centro.tabela_precos) == (raiz, True), "o centro fica igual"
    assert "Teste CC 10" in [n for n, _p in await _segmentos(db)], "a raiz não saiu"


# ================================================================ (i) 1.001 e (j) não administrador


async def test_i_mais_de_mil_recusa_tudo(client, db, make_user, auth_as, base):
    await _admin(make_user, auth_as)
    livre = await _incluir(client, "Teste CC 12")
    ids = [str(uuid.uuid4()) for _ in range(LIMITE)] + [livre]
    assert len(ids) == 1001
    for extra in ({}, {"so_conferir": True}):
        r = await _lote(client, ids, **extra)
        assert len(r["recusados"]) == 1001
        assert {x["motivo"] for x in r["recusados"]} == {MOTIVO_LIMITE}
        assert not r.get("excluidos") and not r.get("detalhes")
    assert "Teste CC 12" in [n for n, *_ in await _lista(client)]


async def test_j_nao_administrador_recusado_nos_dois_modos(client, db, make_user, auth_as, base):
    await _admin(make_user, auth_as)
    livre = await _incluir(client, "Teste CC 13")
    auth_as(
        await make_user(
            permissions={"cadastro_produtos": {"view": True, "edit": True, "delete": True}}
        )
    )
    for extra in ({}, {"so_conferir": True}):
        r = await client.post(LOTE, json={"ids": [livre], **extra})
        assert r.status_code == 403, r.text
        assert r.json()["detail"]["code"] == "admin_only"
    # Também o incluir (o servidor recusa os dois, como hoje).
    r = await client.post(ROTA, json={"nome": "Teste CC 14"})
    assert r.status_code == 403
    nomes = [n for n, *_ in await _lista(client)]
    assert "Teste CC 13" in nomes and "Teste CC 14" not in nomes
