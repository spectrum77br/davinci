"""18/12/2026 — Pedidos › Manutenção › "Finalizar manutenção", dois pedidos do dono (Eduardo):

1) "Quando ele colocar em salvado, geralmente volta para DV, que é o estoque dela, porque é um
   usado... Nesse aqui tem que voltar para DV." Para CELULAR, no Salvado e na Sucata (o z novo, de
   usado) o .dv passa a valer (aparece na janela e o servidor aceita); o .cd continua fora nas três;
   no Novo (a peça volta ao próprio código, estoque de venda) o celular segue sem .cd e sem .dv. O
   .dv nunca vem marcado sozinho (a pessoa escolhe). O que não é celular não muda.

2) "O usuário thatcher não tem acesso para poder finalizar o produto" ("isso tem que se basear na
   configuração de grupo", "não pode ter uma trava", "se marcar que é para ver é para ver"): quem
   tem a linha Pedidos › Manutenção dos grupos com Ver e Editar grava o Técnico, o Serviço e o
   Valor, lê a prévia e finaliza — só nas linhas que vê na lista (fora da cerca: o mesmo 404 do que
   não existe). Ver sem Editar continua só leitura (403). O Financeiro continua só do
   administrador.

O ERP é o de verdade (as fixtures da M-838 e da M-863). O Bling é de mentira e nada chega nele.
Só dados FALSOS.
"""

# ruff: noqa: F811
from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import BlingOrder, Devolution, HistoricoAlteracao, UserRole
from app.models.enums import UserStatus
from app.services import erp_acesso
from app.services import manutencao_finalizar as mf
from tests.test_manutencao_condicao_m863 import (  # noqa: F401 — as fixtures
    _previa,
    _saldos,
    estoque,
)
from tests.test_manutencao_finalizar_m838 import (  # noqa: F401 — as fixtures
    CHAVE,
    ROTA,
    _da_previa,
    _finalizar,
    _lanc,
    _linha,
    _logar,
    _pedido,
    _regra,
    _sem_bling,
    _tag_id,
    cena,
    erp,
)

# asyncio_mode = "auto" (pyproject): sem o pytestmark, as funções síncronas não levam a marca.

CELULAR_NOVO = [".ci", ".pi", ".ra", ".sp"]
CELULAR_Z = [".ci", ".dv", ".pi", ".ra", ".sp"]
TUDO = {"view": True, "edit": True, "delete": True}
VE = {"view": True, "edit": True, "delete": False}
V = {"view": True, "edit": False, "delete": False}
NADA = {"view": False, "edit": False, "delete": False}


def _arms(c: dict) -> list[str]:
    return [a["armazem"] for a in c["armazens"]]


# ================================================================ 1) celular no .dv


def test_fora_do_celular_pela_condicao():
    assert mf.fora_do_celular(mf.NOVO) == {".cd", ".dv"}
    assert mf.fora_do_celular(mf.SALVADO) == {".cd"}
    assert mf.fora_do_celular(mf.SUCATA) == {".cd"}
    tags = [".sp", ".cd", ".dv", ".pi"]
    assert [a["armazem"] for a in mf.armazens_da_janela(tags, True, mf.NOVO)] == [".pi", ".sp"]
    assert [a["armazem"] for a in mf.armazens_da_janela(tags, True, mf.SALVADO)] == [
        ".dv",
        ".pi",
        ".sp",
    ]
    # Sem a condição, a regra mais estreita (a do Novo); o que não é celular, todos.
    assert [a["armazem"] for a in mf.armazens_da_janela(tags, True)] == [".pi", ".sp"]
    assert len(mf.armazens_da_janela(tags, False, mf.NOVO)) == 4
    assert mf.armazem_escolhido("dv", tags, True, condicao=mf.SUCATA) == ".dv"
    for condicao, msg in (
        (mf.SALVADO, "Celular salvado ou sucata não vai para o .cd: escolha outro armazém."),
        (mf.SUCATA, "Celular salvado ou sucata não vai para o .cd: escolha outro armazém."),
    ):
        with pytest.raises(mf.RecusaError) as e:
            mf.armazem_escolhido(".cd", tags, True, condicao=condicao)
        assert (e.value.code, e.value.message) == ("armazem_celular", msg)
    assert mf.armazem_escolhido(".cd", tags, False, condicao=mf.SALVADO) == ".cd"
    # O sugerido nunca é o .dv do celular (a pessoa escolhe), nem quando o código vendido é .dv.
    vendido_no_dv = SimpleNamespace(sku="dg053.dv")
    assert mf.armazem_sugerido(vendido_no_dv, tags, True) is None
    assert mf.armazem_sugerido(vendido_no_dv, tags, False) == ".dv"


async def test_previa_do_celular_dv_so_no_salvado_e_na_sucata(client, db, cena, estoque, auth_as):
    """O pedido 2000014884281193 (dg053, celular, vendido no .ci): o Novo sem .cd e .dv; o Salvado e
    a Sucata com o .dv; o sugerido é o do código vendido, nunca o .dv."""
    await _pedido(db)
    row = await _lanc(db, "dg010.sp")
    auth_as(cena.harry)

    p = await _previa(client, row)

    assert p["celular"] is True
    novo, salvado, sucata = (_da_previa(p, c) for c in ("Novo", "Salvado", "Sucata"))
    assert _arms(novo) == CELULAR_NOVO
    assert _arms(salvado) == CELULAR_Z
    assert _arms(sucata) == CELULAR_Z
    assert {c["armazem"] for c in (novo, salvado, sucata)} == {".sp"}
    assert {"armazem": ".dv", "nome": "dv"} in salvado["armazens"]
    _sem_bling(cena)


async def test_previa_do_que_nao_e_celular_nao_muda(client, db, cena, estoque, auth_as):
    await _pedido(db)
    mala = await _lanc(db, "b031.18")
    auth_as(cena.harry)

    p = await _previa(client, mala)

    assert p["celular"] is False
    for c in ("Salvado", "Sucata"):
        assert _arms(_da_previa(p, c)) == [".cd", ".ci", ".dv", ".pi", ".ra", ".sp"], c
    assert _arms(_da_previa(p, "Novo")) == [".cd"]


async def test_salvado_do_celular_vai_para_o_dv(client, db, cena, estoque, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    r = await _finalizar(client, row, condicao="Salvado", armazem=".dv", campos={})

    assert r.status_code == 200, r.text
    j = r.json()
    assert (j["condicao"], j["codigo"], j["armazem"], j["estoque_status"]) == (
        "Salvado",
        "z0400",
        "dv",
        "ok",
    )
    assert j["resumo"].endswith("z0400 criado (Salvado) · entrada no armazém dv")
    # REGRA SEM TAG: a entrada no z sem tag; o .dv é a Tag de envio do cadastro dele.
    regra = await _regra(db, "z0400")
    assert regra.tag_envio_id == await _tag_id(db, ".dv")
    assert sum(_saldos(estoque, "z0400").values()) == 1
    row = await _linha(db, row)
    assert (row.manutencao_destino, row.estoque_destino_sku, row.peca_situacao_id) == (
        "Usado",
        "z0400",
        545902,
    )
    _sem_bling(cena)


async def test_sucata_do_celular_vai_para_o_dv(client, db, cena, estoque, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    r = await _finalizar(client, row, condicao="Sucata", armazem="dv", campos={})

    assert r.status_code == 200, r.text
    assert (r.json()["condicao"], r.json()["codigo"], r.json()["armazem"]) == (
        "Sucata",
        "z0400",
        "dv",
    )
    assert (await _regra(db, "z0400")).tag_envio_id == await _tag_id(db, ".dv")
    assert sum(_saldos(estoque, "z0400").values()) == 1
    _sem_bling(cena)


async def test_novo_do_celular_no_dv_e_recusado(client, db, cena, estoque, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    for arm in (".dv", "dv"):
        r = await _finalizar(client, row, condicao="Novo", armazem=arm)
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == {
            "code": "armazem_celular",
            "message": "Celular novo não vai para o .cd nem para o .dv: escolha outro armazém.",
        }
    row = await _linha(db, row)
    assert (row.manutencao_finalizada_em, row.peca_armazem, row.peca_entrada_sku) == (
        None,
        None,
        None,
    )
    assert _saldos(estoque, "dg010") == {}
    _sem_bling(cena)


async def test_cd_recusado_para_celular_nas_tres(client, db, cena, estoque, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    for condicao, msg in (
        ("Novo", "Celular novo não vai para o .cd nem para o .dv: escolha outro armazém."),
        ("Salvado", "Celular salvado ou sucata não vai para o .cd: escolha outro armazém."),
        ("Sucata", "Celular salvado ou sucata não vai para o .cd: escolha outro armazém."),
    ):
        r = await _finalizar(client, row, condicao=condicao, armazem=".cd")
        assert (r.status_code, r.json()["detail"]) == (
            422,
            {"code": "armazem_celular", "message": msg},
        ), condicao
    assert (await _linha(db, row)).manutencao_finalizada_em is None
    assert await _regra(db, "z0400") is None
    _sem_bling(cena)


# ================================================================ 2) a caixinha do grupo


def _pessoa(permissions, *, role=UserRole.USER, status=UserStatus.ACTIVE, tags=("dv",), **mais):
    return SimpleNamespace(
        id=uuid4(),
        email=f"x-{uuid4().hex[:6]}@davinci-test.com",
        role=role,
        status=status,
        permissions=permissions,
        stock_tags=list(tags),
        **mais,
    )


@pytest.mark.parametrize(
    ("permissions", "tags", "edita"),
    [
        # A Thatcher: a linha Pedidos › Manutenção com Ver, Editar e Excluir (e a Pedidos inteira).
        ({"pedidos_manutencao": TUDO, "erp_pedidos": TUDO}, ("dv",), True),
        ({"pedidos_manutencao": VE}, ("pi",), True),
        ({"pedidos_manutencao": {"view": True, "edit": False, "delete": True}}, ("pi",), True),
        # Sem a aba Produtos do Estoque também (o botão do Estoque é que pede a aba).
        ({"pedidos_manutencao": VE, "estoque_produtos": NADA}, ("pi",), True),
        ({"pedidos_manutencao": VE, "controle_estoque_pedidos_todas_tags": True}, (), True),
        # Ver sem Editar: só leitura. Editar sem Ver: nada. Sem tag nem gerente: nada.
        ({"pedidos_manutencao": V, "erp_pedidos": TUDO}, ("pi",), False),
        ({"pedidos_manutencao": {"view": False, "edit": True, "delete": True}}, ("pi",), False),
        ({"pedidos_manutencao": VE}, (), False),
        ({"erp_pedidos": TUDO}, ("pi",), False),
        ({"pedidos_manutencao": True}, ("pi",), False),
    ],
)
def test_edita_manutencao_pela_caixinha_do_grupo(permissions, tags, edita):
    assert erp_acesso.edita_manutencao(_pessoa(permissions, tags=tags)) is edita


def test_edita_manutencao_administrador_e_suspenso(monkeypatch):
    adm = _pessoa({"pedidos_manutencao": TUDO}, role=UserRole.ADMIN)
    assert erp_acesso.edita_manutencao(adm) is False, "administrador fora da lista: não abre"
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({adm.email}))
    assert erp_acesso.edita_manutencao(adm) is True, "o Pedidos inteiro"
    suspenso = _pessoa({"pedidos_manutencao": TUDO}, status=UserStatus.SUSPENDED)
    assert erp_acesso.edita_manutencao(suspenso) is False


async def _como_a_thatcher(db, make_user, permissions=None, tags=("pi",)):
    """Role user, com a linha Pedidos › Manutenção (Ver, Editar, Excluir) e a Pedidos, como no
    cadastro do grupo dela; a tag de estoque é a da cena (a cerca é a da lista)."""
    u = await make_user(
        role=UserRole.USER,
        permissions=permissions or {"pedidos_manutencao": TUDO, "erp_pedidos": TUDO},
    )
    u.stock_tags = list(tags)
    await db.commit()
    return u


async def _cerca(db):
    """O pedido 313500 (um item .pi) está na cerca de quem tem a tag pi; o 313501 (um item .sp),
    fora."""
    db.add_all(
        [
            BlingOrder(bling_id=91, numero="313500", item_codigo="dg010.pi", item_index=0),
            BlingOrder(bling_id=92, numero="313501", item_codigo="dg010.sp", item_index=0),
        ]
    )
    await db.commit()


async def test_com_editar_finaliza_dentro_da_cerca(client, db, cena, estoque, make_user, auth_as):
    await _cerca(db)
    dentro = await _lanc(db, "dg010.pi", pedido="313500")
    ela = await _como_a_thatcher(db, make_user)
    auth_as(ela)

    lista = (await client.get(ROTA)).json()
    assert (lista["pode_editar"], lista["pode_financeiro"]) == (True, False)
    [item] = lista["itens"]
    assert item["id"] == str(dentro.id) and item["pode_finalizar"] is True
    assert "financeiro_lancado_em" not in item and "pode_financeiro" not in item

    r = await client.get(f"{ROTA}/{dentro.id}/finalizar")
    assert r.status_code == 200, r.text
    # O armazém da janela não é cortado pelas tags dela: os mesmos da janela do administrador.
    assert _arms(_da_previa(r.json(), "Salvado")) == CELULAR_Z

    r = await _finalizar(client, dentro, condicao="Salvado", armazem=".dv", campos={})

    assert r.status_code == 200, r.text
    assert (r.json()["codigo"], r.json()["armazem"]) == ("z0400", "dv")
    row = await _linha(db, dentro)
    assert (row.manutencao_finalizada_por, row.peca_situacao_id) == (ela.id, 545902)
    # O Tentar de novo / o 2º clique (a mesma rota): o estado gravado, nada a mais.
    r = await _finalizar(client, dentro, chave={"Idempotency-Key": "outra-aba-1812"}, armazem=".dv")
    assert r.status_code == 200 and r.json()["codigo"] == "z0400"
    assert sum(_saldos(estoque, "z0400").values()) == 1
    _sem_bling(cena)


async def test_com_editar_grava_o_tecnico_e_o_historico_fica_com_ela(
    client, db, cena, estoque, make_user
):
    await _cerca(db)
    dentro = await _lanc(db, "dg010.pi", pedido="313500")
    ela = await _como_a_thatcher(db, make_user)
    _logar(client, ela)

    r = await client.patch(f"{ROTA}/{dentro.id}", json={"tecnico": None})

    assert r.status_code == 200, r.text
    assert r.json()["tecnico"] is None
    alts = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela == "devolutions")
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    assert [a.ator_id for a in alts if a.operacao == "U"] == [ela.id]


async def test_com_editar_fora_da_cerca_e_404_sem_dizer_se_existe(
    client, db, cena, estoque, make_user, auth_as
):
    await _cerca(db)
    fora = await _lanc(db, "dg010.sp", pedido="313501")
    sem_numero = await _lanc(db, "dg010.pi", pedido=None)
    ela = await _como_a_thatcher(db, make_user)
    auth_as(ela)
    assert (await client.get(ROTA)).json()["itens"] == []

    nao_achado = {
        "code": "lancamento_nao_encontrado",
        "message": "Lançamento não encontrado: atualize a lista.",
    }
    for lanc_id in (fora.id, sem_numero.id, uuid4()):
        alvo = SimpleNamespace(id=lanc_id)
        respostas = [
            await client.get(f"{ROTA}/{lanc_id}/finalizar"),
            await _finalizar(client, alvo, condicao="Salvado", armazem=".dv"),
            await client.patch(f"{ROTA}/{lanc_id}", json={"tecnico": None}),
        ]
        for r in respostas:
            assert (r.status_code, r.json()["detail"]) == (404, nao_achado), r.text
    for row in (fora, sem_numero):
        row = await _linha(db, row)
        assert (row.manutencao_finalizada_em, row.tecnico) == (None, "Ozarias")
    assert await _regra(db, "z0400") is None
    _sem_bling(cena)


async def test_so_ver_continua_so_leitura(client, db, cena, estoque, make_user, auth_as):
    await _cerca(db)
    dentro = await _lanc(db, "dg010.pi", pedido="313500")
    so_ve = await _como_a_thatcher(
        db, make_user, permissions={"pedidos_manutencao": V, "erp_pedidos": TUDO}
    )
    auth_as(so_ve)

    lista = (await client.get(ROTA)).json()
    assert [i["id"] for i in lista["itens"]] == [str(dentro.id)]
    assert lista["pode_editar"] is False
    for r in (
        await client.get(f"{ROTA}/{dentro.id}/finalizar"),
        await _finalizar(client, dentro, condicao="Salvado", armazem=".dv"),
        await client.patch(f"{ROTA}/{dentro.id}", json={"tecnico": None}),
    ):
        assert (r.status_code, r.json()["detail"]) == (403, {"code": "erp_sem_acesso"})
    row = await _linha(db, dentro)
    assert (row.manutencao_finalizada_em, row.tecnico) == (None, "Ozarias")


async def test_o_financeiro_continua_so_do_administrador(
    client, db, cena, estoque, make_user, auth_as
):
    await _cerca(db)
    dentro = await _lanc(db, "dg010.pi", pedido="313500")
    ela = await _como_a_thatcher(db, make_user)
    auth_as(ela)
    r = await _finalizar(client, dentro, condicao="Salvado", armazem=".sp", campos={})
    assert r.status_code == 200, r.text

    ids = [str(dentro.id)]
    for rota, corpo in (
        (f"{ROTA}/financeiro/previa", {"ids": ids}),
        (f"{ROTA}/financeiro", {"ids": ids, "agente_id": str(uuid4()), "vencimento": "2026-12-30"}),
    ):
        r = await client.post(rota, json=corpo, headers=CHAVE)
        assert r.status_code == 403, (rota, r.text)
    row = await _linha(db, dentro)
    assert (row.financeiro_conta_id, row.financeiro_lancado_em) == (None, None)
    item = next(i for i in (await client.get(ROTA)).json()["itens"] if i["id"] == str(dentro.id))
    assert "pode_financeiro" not in item


async def test_o_me_manda_a_caixinha_editar(client, db, cena, make_user):
    casos = (
        ({"pedidos_manutencao": TUDO, "erp_pedidos": TUDO}, True, True),
        ({"pedidos_manutencao": V, "erp_pedidos": TUDO}, True, False),
        ({"erp_pedidos": TUDO}, False, False),
    )
    for permissions, ve, edita in casos:
        u = await _como_a_thatcher(db, make_user, permissions=permissions)
        _logar(client, u)
        me = (await client.get("/api/auth/me")).json()
        assert (me["erp_manutencao"], me["erp_manutencao_editar"]) == (ve, edita), permissions
    _logar(client, cena.harry)
    assert (await client.get("/api/auth/me")).json()["erp_manutencao_editar"] is True


async def test_a_cerca_le_a_linha_antes_da_trava_e_o_segundo_post_ve_o_gravado(
    client, db, cena, estoque, make_user, auth_as
):
    """A cerca lê a linha antes da trava e a tira da sessão: a finalização lê a linha de novo com
    FOR UPDATE; o 2º POST (outra aba, outra condição) vê a linha já finalizada e nada duplica."""
    await _cerca(db)
    dentro = await _lanc(db, "dg010.pi", pedido="313500")
    ela = await _como_a_thatcher(db, make_user)
    auth_as(ela)
    a = await _finalizar(client, dentro, condicao="Sucata", armazem=".dv", campos={})
    b = await _finalizar(
        client,
        dentro,
        chave={"Idempotency-Key": "outra-aba-1812b"},
        condicao="Salvado",
        armazem=".pi",
    )
    assert (a.status_code, b.status_code) == (200, 200), (a.text, b.text)
    assert a.json()["codigo"] == b.json()["codigo"] == "z0400"
    assert b.json()["mensagem"].endswith("O armazém ficou o da primeira vez: dv.")
    destino = await db.scalar(
        select(Devolution.manutencao_destino)
        .where(Devolution.id == dentro.id)
        .execution_options(populate_existing=True)
    )
    assert destino == "Sucata"
    assert sum(_saldos(estoque, "z0400").values()) == 1
