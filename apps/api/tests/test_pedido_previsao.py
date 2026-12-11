"""11/12/2026 (Eduardo) — Pedidos: a ampulheta ("em previsão") e o caminhão ("liberado") ao lado do
número do pedido Em aberto, os dois botões da barra e o filtro (`services/pedido_previsao.py`,
`routers/pedido_previsao.py`). Só leitura, só banco: nada destes testes sai daqui.

O relógio é fixo: 11/12/2026 11:00 em Brasília (14:00 UTC), o dia das fotos do Bling (313604 =
caminhão com "prevista até 11/12"; 313590 = ampulheta com "prevista até 14/12").
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import pytest
from sqlalchemy import func, select

from app.models import (
    BlingOrder,
    Company,
    Marketplace,
    MlPrazoAgenda,
    NfEtiquetaArquivo,
    Store,
    StoreInfo,
    StoreStatus,
    UserRole,
)
from app.services import erp_acesso
from app.services import pedido_previsao as svc

ROTA = "/api/pedidos-venda/previsao"
AGORA = datetime(2026, 12, 11, 14, 0, tzinfo=UTC)  # 11/12 11:00 em Brasília


def brt(dia: int, hora: int, minuto: int = 0, segundo: int = 0, mes: int = 12) -> datetime:
    """Uma hora de Brasília (UTC-3) em dezembro de 2026, como o banco a guarda (UTC)."""
    return datetime(2026, mes, dia, hora, minuto, segundo, tzinfo=UTC) + timedelta(hours=3)


def classifica(**mais):
    base = {
        "situacao": "6",
        "prazo": brt(11, 15),
        "plataforma": "ml",
        "tem_agenda": True,
        "prazo_sla": brt(11, 15),
        "tem_etiqueta": False,
        "agora": AGORA,
    }
    return svc.classificar(**{**base, **mais})


# ─── a regra (função pura) ─────────────────────────────────────────────────────────────────────


def test_mercado_livre_com_agenda_decide_pela_hora_do_sla():
    # 313590 das fotos: o ML ainda segura (SLA só com o dia, 23:59) = ampulheta.
    assert classifica(prazo=brt(14, 15), prazo_sla=brt(14, 23, 59, 59)) == "previsao"
    assert classifica(prazo=brt(12, 15), prazo_sla=brt(12, 23, 59)) == "previsao"
    # 313604 das fotos: o ML liberou na véspera (SLA com hora), prazo hoje = caminhão.
    assert classifica(prazo=brt(11, 15), prazo_sla=brt(11, 15)) == "liberado"
    # A venda da tarde já nasce liberada com o prazo AMANHÃ: caminhão, não ampulheta (furo 1).
    assert classifica(prazo=brt(12, 15), prazo_sla=brt(12, 15)) == "liberado"
    assert classifica(prazo=brt(14, 16), prazo_sla=brt(14, 16)) == "liberado"
    # O SLA sem hora segura mesmo com o dia do prazo hoje; a loja não achada com agenda é ML.
    assert classifica(prazo=brt(11, 15), prazo_sla=brt(11, 23, 59)) == "previsao"
    assert classifica(plataforma=None, prazo=brt(14, 15), prazo_sla=brt(14, 23, 59)) == "previsao"


def test_mercado_livre_sem_agenda_so_o_de_hoje_ou_vencido():
    sem = {"tem_agenda": False, "prazo_sla": None}
    assert classifica(prazo=brt(11, 23, 59), **sem) == "liberado"
    assert classifica(prazo=brt(11, 0, 1), **sem) == "liberado"
    assert classifica(prazo=brt(10, 13), **sem) == "liberado"
    assert classifica(prazo=brt(9, 13), **sem) == "liberado"
    # Amanhã (nem o "amanhã 23:59 = hoje" da tela antiga): sem ícone (furo 2).
    assert classifica(prazo=brt(12, 23, 59), **sem) is None
    assert classifica(prazo=brt(12, 13, 30), **sem) is None
    # A linha da agenda sem o SLA guardado não diz se o ML segura: a mesma conta.
    assert classifica(prazo=brt(11, 15), tem_agenda=True, prazo_sla=None) == "liberado"
    assert classifica(prazo=brt(14, 15), tem_agenda=True, prazo_sla=None) is None


@pytest.mark.parametrize("plataforma", ["shopee", "tiktok", "amazon", "SHOPEE", None])
def test_quem_nao_segura_etiqueta_fica_liberado_com_qualquer_prazo(plataforma):
    fora = {"plataforma": plataforma, "tem_agenda": False, "prazo_sla": None}
    assert classifica(prazo=brt(11, 23, 59), **fora) == "liberado"
    assert classifica(prazo=brt(13, 23, 59), **fora) == "liberado"
    assert classifica(prazo=brt(20, 12), **fora) == "liberado"
    assert classifica(prazo=brt(9, 23, 59), **fora) == "liberado"
    assert classifica(prazo=brt(8, 23, 59), **fora) is None


def test_sem_prazo_vencido_ha_tres_dias_e_fora_de_em_aberto_ficam_sem_icone():
    for plataforma in ("ml", "shopee", "magalu", "temu", None):
        assert classifica(prazo=None, plataforma=plataforma) is None
        assert classifica(prazo=None, plataforma=plataforma, tem_agenda=False) is None
    # O anti-zumbi: vencido há 2 dias ainda entra; há 3, não (nem como ampulheta).
    assert classifica(prazo=brt(9, 0, 1)) == "liberado"
    assert classifica(prazo=brt(8, 23, 59)) is None
    assert classifica(prazo=brt(8, 15), prazo_sla=brt(8, 23, 59)) is None
    assert classifica(prazo=brt(9, 15), prazo_sla=brt(9, 23, 59)) == "previsao"
    # Só "Em aberto": Em digitação (21), Em andamento (15), vazio.
    for situacao in ("21", "15", 21, "", None, "60", " 9 "):
        assert classifica(situacao=situacao) is None
    assert classifica(situacao=6) == "liberado" and classifica(situacao=" 6 ") == "liberado"


def test_com_a_etiqueta_guardada_nunca_e_previsao():
    segurado = {"prazo": brt(14, 15), "prazo_sla": brt(14, 23, 59)}
    assert classifica(**segurado) == "previsao"
    assert classifica(**segurado, tem_etiqueta=True) == "liberado"
    # A etiqueta não inventa ícone onde a regra não dá nenhum, e não muda o liberado.
    assert classifica(prazo=None, tem_etiqueta=True) is None
    assert classifica(prazo=brt(7, 15), prazo_sla=brt(7, 23, 59), tem_etiqueta=True) is None
    assert classifica(tem_etiqueta=True) == "liberado"
    for plataforma in ("ml", "shopee", "tiktok", "amazon", "magalu", None):
        for agenda in (True, False):
            for sla in (None, brt(14, 23, 59), brt(14, 15)):
                r = classifica(
                    plataforma=plataforma, tem_agenda=agenda, prazo_sla=sla, prazo=brt(14, 15),
                    tem_etiqueta=True,
                )
                assert r != "previsao"


def test_a_virada_do_dia_e_a_de_brasilia():
    sem = {"tem_agenda": False, "prazo_sla": None}
    # 23:30 de 11/12 em Brasília já é 02:30 de 12/12 em UTC: o dia ainda é 11.
    as_2330 = brt(11, 23, 30)
    assert as_2330.date().day == 12, "em UTC já virou"
    assert classifica(prazo=brt(11, 15), agora=as_2330, **sem) == "liberado"
    assert classifica(prazo=brt(12, 15), agora=as_2330, **sem) is None
    assert classifica(prazo=brt(9, 15), agora=as_2330, **sem) == "liberado"
    assert classifica(prazo=brt(8, 15), agora=as_2330, **sem) is None
    # 00:30 de 12/12 em Brasília: o de amanhã virou o de hoje e o anti-zumbi andou um dia.
    as_0030 = brt(12, 0, 30)
    assert classifica(prazo=brt(12, 15), agora=as_0030, **sem) == "liberado"
    assert classifica(prazo=brt(13, 15), agora=as_0030, **sem) is None
    assert classifica(prazo=brt(10, 15), agora=as_0030, **sem) == "liberado"
    assert classifica(prazo=brt(9, 15), agora=as_0030, **sem) is None
    # O prazo às 23:59 de Brasília (02:59 UTC do dia seguinte) é do dia de Brasília.
    assert classifica(prazo=brt(11, 23, 59), agora=as_2330, **sem) == "liberado"
    assert classifica(prazo=brt(11, 23, 59), agora=as_0030, **sem) == "liberado"
    # A hora do SLA também é lida em Brasília: 23:59 de lá = 02:59 UTC.
    assert classifica(prazo=brt(14, 15), prazo_sla=datetime(2026, 12, 15, 2, 59, tzinfo=UTC)) == (
        "previsao"
    )
    assert classifica(prazo=brt(14, 15), prazo_sla=datetime(2026, 12, 14, 23, 59, tzinfo=UTC)) == (
        "liberado"
    ), "23:59 em UTC são 20:59 em Brasília: tem hora"


# ─── a rota ────────────────────────────────────────────────────────────────────────────────────

VER = {"erp_pedidos": {"view": True, "edit": False, "delete": False}}
ESTOQUE = {"controle_estoque": {"view": True, "edit": True, "delete": False}}
LOJA_ML, LOJA_SHOPEE, LOJA_TIKTOK, LOJA_AMAZON, LOJA_MAGALU = "9101", "9102", "9103", "9104", "9105"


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
    u = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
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


def pedido(bling_id, numero, loja, prazo, *, situacao="6", codigos=("a001.pi",)):
    return [
        BlingOrder(
            bling_id=bling_id,
            numero=numero,
            loja=loja,
            item_codigo=codigo,
            item_index=i,
            situacao=situacao,
            # Só a primeira linha do pedido traz o prazo (as outras repetem ou vêm vazias).
            marketplace_ship_deadline=prazo if i == 0 else None,
        )
        for i, codigo in enumerate(codigos)
    ]


def agenda(bling_id, prazo, sla):
    return MlPrazoAgenda(
        bling_id=bling_id,
        logistic_type="xd_drop_off",
        referencia=AGORA,
        referencia_campo="liberacao_etiqueta",
        prazo_sla=sla,
        prazo=prazo,
        vendido_ate=time(10, 0),
        envie_ate=time(15, 0),
    )


def etiqueta(numero, blob=b"%PDF"):
    return NfEtiquetaArquivo(
        pedido_bling=numero, filename="e.pdf", content_type="application/pdf", blob=blob
    )


@pytest.fixture
async def cenario(db):
    """As lojas (uma por plataforma) e os pedidos do exemplo:

    liberado  313604 ML liberado, prazo hoje 15:00 (.pi)     313610 ML liberado, prazo amanhã (mala)
              313620 ML sem agenda, prazo hoje (.pi)          313630 Shopee, prazo 13/12 (.pi)
              313631 TikTok, prazo hoje (mala)                313632 Amazon, vencido ontem (.sp)
              313650 ML segurado, mas com a etiqueta guardada (.pi)
    previsao  313590 ML segurado até 14/12 (.pi, 2 itens)     313593 ML segurado até 14/12 (mala)
    sem ícone 313621 ML sem agenda, prazo amanhã (.pi)        313640 Magalu, sem prazo (.pi)
              313641 Shopee, vencido há 3 dias (mala)
    fora      313700 Em digitação, 313701 Em andamento, 313702 Cancelado e 313703 Aguardando
              cancelamento (83955), todos com o prazo de hoje ou futuro
    """
    empresa = Company(razao_social="Loja de Teste", apelido="previsao-teste")
    db.add(empresa)
    await db.flush()
    for loja, marketplace in (
        (LOJA_ML, Marketplace.ML),
        (LOJA_SHOPEE, Marketplace.SHOPEE),
        (LOJA_TIKTOK, Marketplace.TIKTOK),
        (LOJA_AMAZON, Marketplace.AMAZON),
        (LOJA_MAGALU, Marketplace.MAGALU),
    ):
        db.add(
            Store(
                company_id=empresa.id,
                marketplace=marketplace,
                status=StoreStatus.ACTIVE,
                bling_store_id=int(loja),
            )
        )
    db.add_all(
        [
            *pedido(1, "313604", LOJA_ML, brt(11, 15)),
            agenda(1, brt(11, 15), brt(11, 15)),
            *pedido(2, "313610", LOJA_ML, brt(12, 16), codigos=("b007.20",)),
            agenda(2, brt(12, 16), brt(12, 16)),
            *pedido(3, "313620", LOJA_ML, brt(11, 23, 59)),
            *pedido(4, "313630", LOJA_SHOPEE, brt(13, 23, 59)),
            *pedido(5, "313631", LOJA_TIKTOK, brt(11, 18), codigos=("b007.20",)),
            *pedido(6, "313632", LOJA_AMAZON, brt(10, 12), codigos=("a001.sp",)),
            *pedido(7, "313650", LOJA_ML, brt(14, 15)),
            agenda(7, brt(14, 15), brt(14, 23, 59, 59)),
            etiqueta("313650"),
            *pedido(8, "313590", LOJA_ML, brt(14, 15), codigos=("dg090.pi", "a001.pi")),
            agenda(8, brt(14, 15), brt(14, 23, 59, 59)),
            *pedido(9, "313593", LOJA_ML, brt(14, 15), codigos=("b007.20",)),
            agenda(9, brt(14, 15), brt(14, 23, 59, 59)),
            # A linha só com a nota (arquivo vazio) não é etiqueta: o 313593 segue em previsão.
            etiqueta("313593", blob=b""),
            *pedido(10, "313621", LOJA_ML, brt(12, 23, 59)),
            *pedido(11, "313640", LOJA_MAGALU, None),
            *pedido(12, "313641", LOJA_SHOPEE, brt(8, 23, 59), codigos=("b007.20",)),
            *pedido(13, "313700", LOJA_ML, brt(11, 15), situacao="21"),
            agenda(13, brt(11, 15), brt(11, 15)),
            *pedido(14, "313701", LOJA_SHOPEE, brt(11, 23, 59), situacao="15"),
            *pedido(15, "313702", LOJA_ML, brt(14, 15), situacao="12"),
            agenda(15, brt(14, 15), brt(14, 23, 59, 59)),
            # Aguardando cancelamento (83955): nem caminhão (o prazo é hoje), nem contagem.
            *pedido(16, "313703", LOJA_SHOPEE, brt(11, 23, 59), situacao="83955"),
            *pedido(17, "313704", LOJA_ML, brt(11, 15), situacao="83955"),
            agenda(17, brt(11, 15), brt(11, 15)),
        ]
    )
    await db.commit()


LIBERADOS = ["313604", "313610", "313620", "313630", "313631", "313632", "313650"]
EM_PREVISAO = ["313590", "313593"]


def grupos(r) -> dict[str, list[str]]:
    assert r.status_code == 200, r.text
    d = r.json()
    assert [g["chave"] for g in d["grupos"]] == ["liberado", "previsao"]
    for g in d["grupos"]:
        assert g["pedidos"] == len(g["numeros"]), "a contagem é a da lista de números"
    saida = {g["chave"]: g["numeros"] for g in d["grupos"]}
    assert not set(saida["liberado"]) & set(saida["previsao"]), "ninguém nos dois grupos"
    # Ícone, contador e filtro saem da mesma resposta: `itens` são os dois grupos, nada a mais.
    assert {n: i["grupo"] for n, i in d["itens"].items()} == {
        **dict.fromkeys(saida["liberado"], "liberado"),
        **dict.fromkeys(saida["previsao"], "previsao"),
    }
    return saida


async def test_o_administrador_ve_os_dois_grupos(client, db, cenario, harry):
    r = await client.get(ROTA)
    assert grupos(r) == {"liberado": LIBERADOS, "previsao": EM_PREVISAO}
    d = r.json()
    assert d["lido_em"] == AGORA.isoformat()
    assert d["sem_icone"] == 3, "313621, 313640 e 313641: Em aberto, sem ícone"
    # O prazo vai com fuso (a tela mostra o de Brasília em qualquer computador); pedido de vários
    # itens conta uma vez, com o prazo dele.
    assert d["itens"]["313604"] == {"grupo": "liberado", "prazo": brt(11, 15).isoformat()}
    assert d["itens"]["313590"] == {"grupo": "previsao", "prazo": brt(14, 15).isoformat()}
    assert datetime.fromisoformat(d["itens"]["313630"]["prazo"]) == brt(13, 23, 59)
    # Situação diferente de 6 fica fora de tudo (nem ícone, nem contagem).
    for fora in ("313700", "313701", "313702", "313621", "313640", "313641"):
        assert fora not in d["itens"]
    # Aguardando cancelamento (a etiqueta nem imprime mais, routers/estoque) e Cancelado: fora dos
    # dois grupos e também do "sem ícone", que só conta os Em aberto.
    for fora in ("313702", "313703", "313704"):
        assert fora not in d["itens"]
        assert all(fora not in g["numeros"] for g in d["grupos"])


async def test_so_leitura(client, db, cenario, harry):
    async def retrato():
        return [
            (await db.execute(select(func.count()).select_from(m))).scalar_one()
            for m in (BlingOrder, NfEtiquetaArquivo, MlPrazoAgenda, Store)
        ], (
            await db.execute(
                select(NfEtiquetaArquivo.impressa_em, NfEtiquetaArquivo.updated_at).where(
                    NfEtiquetaArquivo.pedido_bling == "313650"
                )
            )
        ).one()

    antes = await retrato()
    assert (await client.get(ROTA)).status_code == 200
    assert await retrato() == antes, "a leitura não carimba impressão nem cria linha"
    assert (await client.post(ROTA, json={})).status_code == 405


async def test_o_operador_de_armazem_so_ve_os_da_cerca_dele(
    client, db, cenario, pessoa_de, auth_as
):
    # O operador do Controle de Estoque (a aba travada do armazém), tag .pi.
    pi = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=["pi"])
    assert erp_acesso.situacoes_do_armazem(pi) == (6, 21, 15), "é o armazém travado"
    auth_as(pi)
    r = await client.get(ROTA)
    assert grupos(r) == {
        "liberado": ["313604", "313620", "313630", "313650"],
        "previsao": ["313590"],
    }
    assert r.json()["sem_icone"] == 2, "313621 e 313640 (o 313641 é da mala)"
    # Quem consulta pelos grupos (erp_pedidos), tag mala.
    auth_as(await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala"]))
    r = await client.get(ROTA)
    assert grupos(r) == {"liberado": ["313610", "313631"], "previsao": ["313593"]}
    assert r.json()["sem_icone"] == 1
    # O gerente de etiquetas vê todas as tags.
    gerente = await pessoa_de(
        role=UserRole.USER, permissions={**VER, "controle_estoque_pedidos_todas_tags": True}
    )
    auth_as(gerente)
    assert grupos(await client.get(ROTA)) == {"liberado": LIBERADOS, "previsao": EM_PREVISAO}


async def test_pedido_dividido_entre_armazens_aparece_para_os_dois(
    client, db, pessoa_de, auth_as
):
    db.add_all(
        [
            *pedido(21, "313800", None, brt(11, 23, 59), codigos=("a001.pi", "b007.20")),
            *pedido(22, "313801", None, brt(11, 23, 59), codigos=("a001.sp",)),
        ]
    )
    await db.commit()
    for tags, esperado in ((["pi"], ["313800"]), (["mala"], ["313800"]), (["sp"], ["313801"])):
        auth_as(await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=tags))
        svc.esquecer()
        assert grupos(await client.get(ROTA))["liberado"] == esperado, tags


async def test_a_equipe_de_vendas_so_ve_as_lojas_dela(
    client, db, cenario, harry, pessoa_de, auth_as
):
    db.add_all(
        [
            StoreInfo(
                user_id=harry.id, platform="ml", account_name="conta-ml",
                bling_store_id=LOJA_ML, sales_team=101,
            ),
            StoreInfo(
                user_id=harry.id, platform="shopee", account_name="conta-shopee",
                bling_store_id=LOJA_SHOPEE, sales_team=102,
            ),
        ]
    )
    await db.commit()
    todas = {**VER, "controle_estoque_pedidos_todas_tags": True}
    auth_as(await pessoa_de(role=UserRole.USER, permissions=todas, sales_teams=[102]))
    r = await client.get(ROTA)
    assert grupos(r) == {"liberado": ["313630"], "previsao": []}
    assert r.json()["sem_icone"] == 1, "o 313641, da Shopee"
    # Equipe e tag juntas: só o que é das duas.
    auth_as(
        await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala"], sales_teams=[101])
    )
    assert grupos(await client.get(ROTA)) == {"liberado": ["313610"], "previsao": ["313593"]}


async def test_quem_le_a_tela_e_nao_tem_tag_recebe_vazio_e_nao_erro(
    client, db, cenario, pessoa_de, auth_as, monkeypatch
):
    """A cerca das outras telas responde 403 no_stock_tag a quem não tem tag de estoque; aqui quem
    passou pela porta nunca vê erro: os grupos zerados (furo 6 da crítica)."""
    sem_tag = await pessoa_de(role=UserRole.USER, permissions=VER)
    # Pela porta de hoje ele nem entra; o caso é a porta mudar (ou a tag sair com a aba aberta).
    monkeypatch.setattr(erp_acesso, "ve_pedidos", lambda u: True)
    auth_as(sem_tag)
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "grupos": [
            {"chave": "liberado", "pedidos": 0, "numeros": []},
            {"chave": "previsao", "pedidos": 0, "numeros": []},
        ],
        "itens": {},
        "sem_icone": 0,
        "lido_em": AGORA.isoformat(),
    }
    # Uma tag que não é de estoque é o mesmo que nenhuma.
    auth_as(await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["xx"]))
    assert grupos(await client.get(ROTA)) == {"liberado": [], "previsao": []}


async def test_grupo_que_fecha_o_horario_de_corte_recebe_vazio(
    client, db, cenario, pessoa_de, auth_as
):
    pessoa = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["pi"])
    auth_as(pessoa)
    assert grupos(await client.get(ROTA))["previsao"] == ["313590"]
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["corte"], "sem_layout": False}}
    await db.commit()
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    # Sem grupo nenhum: a tela não mostra ícone nem os dois botões (nem a contagem).
    assert r.json() == {"grupos": [], "itens": {}, "sem_icone": 0, "lido_em": AGORA.isoformat()}
    # Outra coluna fechada não mexe na previsão.
    pessoa.colunas_grupo = {"pedidos": {"ocultas": ["cliente", "total"], "sem_layout": True}}
    await db.commit()
    assert grupos(await client.get(ROTA))["previsao"] == ["313590"]
    # O armazém travado tem o Horário de corte entre as colunas de trabalho: continua vendo.
    travado = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=["pi"])
    auth_as(travado)
    assert grupos(await client.get(ROTA))["previsao"] == ["313590"]
    travado.colunas_grupo = {"pedidos": {"ocultas": ["corte"], "sem_layout": False}}
    await db.commit()
    assert (await client.get(ROTA)).json()["grupos"] == []


async def test_a_guarda_de_60s_nao_entrega_a_lista_de_uma_pessoa_a_outra(
    client, db, cenario, harry, pessoa_de, auth_as, monkeypatch
):
    leituras = []
    ler = svc.ler

    async def contando(session, agora):
        leituras.append(agora)
        return await ler(session, agora)

    monkeypatch.setattr(svc, "ler", contando)
    pi = await pessoa_de(role=UserRole.USER, permissions=ESTOQUE, stock_tags=["pi"])
    mala = await pessoa_de(role=UserRole.USER, permissions=VER, stock_tags=["mala"])
    so_pi = {"liberado": ["313604", "313620", "313630", "313650"], "previsao": ["313590"]}
    so_mala = {"liberado": ["313610", "313631"], "previsao": ["313593"]}
    tudo = {"liberado": LIBERADOS, "previsao": EM_PREVISAO}

    # A ordem em que as pessoas chegam não muda o que cada uma recebe.
    for ordem in ((harry, pi, mala), (mala, harry, pi), (pi, mala, harry)):
        svc.esquecer()
        for u in (*ordem, *ordem):
            auth_as(u)
            esperado = tudo if u is harry else so_pi if u is pi else so_mala
            assert grupos(await client.get(ROTA)) == esperado
    assert len(leituras) == 3, "uma leitura do banco por rodada: as outras 5 saíram da guarda"

    # Dentro dos 60 s a guarda vale (o pedido novo ainda não aparece); depois, lê de novo.
    db.add_all(pedido(30, "313900", LOJA_SHOPEE, brt(11, 23, 59), codigos=("b007.20",)))
    await db.commit()
    auth_as(mala)
    assert grupos(await client.get(ROTA)) == so_mala
    relogio = {"t": svc._relogio.monotonic()}
    monkeypatch.setattr(svc._relogio, "monotonic", lambda: relogio["t"])
    relogio["t"] += svc.GUARDA_S - 1
    assert grupos(await client.get(ROTA)) == so_mala
    relogio["t"] += 2
    assert grupos(await client.get(ROTA))["liberado"] == ["313610", "313631", "313900"]
    auth_as(pi)
    assert grupos(await client.get(ROTA)) == so_pi, "o pedido novo é da mala"
    assert len(leituras) == 4

    # A guarda não atravessa a meia-noite de Brasília: o de amanhã vira o de hoje na hora.
    auth_as(harry)
    assert "313621" not in (await client.get(ROTA)).json()["itens"]
    monkeypatch.setattr(svc, "_agora", lambda: brt(12, 0, 0, 30))
    d = (await client.get(ROTA)).json()
    assert d["itens"]["313621"]["grupo"] == "liberado" and len(leituras) == 5
    assert d["lido_em"] == brt(12, 0, 0, 30).isoformat()


async def test_sem_permissao_e_403(client, db, cenario, pessoa_de, auth_as):
    casos = (
        # Administrador fora da lista do ERP.
        {"role": UserRole.ADMIN, "email": "fora@davinci-test.com"},
        # Sem a permissão do Pedidos nem o Controle de Estoque.
        {"role": UserRole.USER, "permissions": {}, "stock_tags": ["pi"]},
        # Com a permissão e sem tag de estoque.
        {"role": UserRole.USER, "permissions": VER},
    )
    for caso in casos:
        auth_as(await pessoa_de(**caso))
        r = await client.get(ROTA)
        assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}, caso
    auth_as(None)
    assert (await client.get(ROTA)).status_code == 401
