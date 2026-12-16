# ruff: noqa: F811 — as fixtures vêm do apoio do Zap
"""O Zap pelas contas das Equipes da pessoa, e as Redes sociais pelo grupo (M-962, 15/12/2026).

O dono: "deixe ele ver os numeros que pertece a contas a conta dele, se um numero estiver
compartilhado em 2 contas mostre para ambos"; das contas sem equipe, "so adm ve elas".

O que não pode falhar:
  • o número é das contas ligadas a ele em Cadastros › Contas › Celular, pelo TELEFONE: de contas
    de duas equipes, das duas; sem conta, de marca, ou só de conta sem equipe ou arquivada, só do
    administrador; e quem não tem equipe não vê nenhum;
  • Ver vê, Editar responde; sem a chave, ou sem a Caixa, nenhum;
  • o escopo guardado no pedido não passa da transação nem de uma pessoa para a outra;
  • Redes sociais: o Direct e os comentários só com a chave delas.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import event, select

from app.models import (
    AtendimentoCanal,
    Cadastro,
    CadastroStore,
    Company,
    Marca,
    Marketplace,
    Store,
    StoreInfo,
    UserRole,
)
from app.services.atendimento import enviar, escopo, instagram
from app.services.atendimento.enviar import EnvioRecusado
from tests.lojas_da_pessoa import CAIXA, RESPONDE_ZAP, VE_REDES, VE_ZAP, ligar_o_numero
from tests.test_atendimento_direct_contas import _dm, _rede
from tests.zap_apoio import envio, graph, zap  # noqa: F401  (fixtures)

pytestmark = pytest.mark.lojas_por_pessoa  # a regra de verdade, sem o legado do conftest

URL = "/api/atendimento"
TEL = "+55 11 90000-0001"


@pytest.fixture
async def mundo(db, envio, make_user):
    """O número da conversa (um canal "zap:") e uma conta por equipe, mais uma sem equipe."""
    canal = await db.get(AtendimentoCanal, envio.conversa.canal_id)
    dono = await make_user(role=UserRole.ADMIN)
    contas = {
        "um": StoreInfo(user_id=dono.id, platform="shopee", account_name="kia", sales_team=101),
        "dois": StoreInfo(user_id=dono.id, platform="ml", account_name="atlas", sales_team=102),
        "tres": StoreInfo(user_id=dono.id, platform="shopee", account_name="vita", sales_team=103),
        "sem": StoreInfo(user_id=dono.id, platform="shopee", account_name="agil"),
        # O nome do canal não dá o número a ninguém: a conta "charlots" não tem telefone.
        "nome": StoreInfo(
            user_id=dono.id, platform="shopee", account_name="charlots", sales_team=103
        ),
    }
    db.add_all(contas.values())
    await db.commit()
    return SimpleNamespace(
        canal=canal, conversa=envio.conversa, graph=envio.graph, dono=dono, **contas
    )


async def _pessoa(db, make_user, *equipes: int, permissoes=RESPONDE_ZAP):
    u = await make_user(role=UserRole.USER, permissions=permissoes)
    u.sales_teams = list(equipes)
    await db.commit()
    return u


async def _ve(db, user, mundo) -> bool:
    """O canal está no escopo da pessoa? (as duas réguas dizem o mesmo)"""
    no_escopo = mundo.canal.id in (await escopo.escopo_do_atendimento(db, user)).canal_ids
    assert await escopo.pode_o_zap(db, user, mundo.canal.id, responder=False) is no_escopo
    return no_escopo


# ── De quem é o número ───────────────────────────────────────────────────────


async def test_o_numero_de_contas_de_duas_equipes_e_das_duas(db, mundo, make_user):
    await ligar_o_numero(db, mundo.canal, TEL, mundo.um, mundo.dois, mundo.sem)
    um, dois, tres = [await _pessoa(db, make_user, e) for e in (101, 102, 103)]
    assert [await _ve(db, p, mundo) for p in (um, dois, tres)] == [True, True, False]
    assert await _ve(db, await _pessoa(db, make_user, 101, 103), mundo)


async def test_duas_contas_da_mesma_plataforma_no_mesmo_numero(db, mundo, make_user):
    """A grade do Celular mostra uma conta por plataforma; o número é das duas."""
    await ligar_o_numero(db, mundo.canal, TEL, mundo.um, mundo.tres)
    assert await _ve(db, await _pessoa(db, make_user, 101), mundo)
    assert await _ve(db, await _pessoa(db, make_user, 103), mundo)
    assert not await _ve(db, await _pessoa(db, make_user, 102), mundo)


async def test_a_conta_ligada_na_tela_do_celular_tambem_vale(db, mundo, make_user):
    """O vínculo feito na grade (`cadastros_stores`), e o telefone escrito de outro jeito."""
    await ligar_o_numero(db, mundo.canal, TEL)
    for cadastro in await db.scalars(select(Cadastro)):
        await db.delete(cadastro)
    empresa = Company(razao_social="ATLAS LTDA", apelido="atlas")
    db.add(empresa)
    await db.flush()
    loja = Store(company_id=empresa.id, marketplace=Marketplace.ML)
    fone = Cadastro(tipo="fone", codigo="(11) 90000-0001")
    db.add_all([loja, fone])
    await db.flush()
    db.add(CadastroStore(cadastro_id=fone.id, store_id=loja.id))
    await db.commit()
    assert await _ve(db, await _pessoa(db, make_user, 102), mundo)
    assert not await _ve(db, await _pessoa(db, make_user, 101), mundo)


@pytest.mark.parametrize("caso", ["sem conta", "conta sem equipe", "conta arquivada"])
async def test_o_numero_sem_conta_de_equipe_e_so_do_admin(db, mundo, make_user, caso):
    fichas = {"sem conta": [], "conta sem equipe": [mundo.sem], "conta arquivada": [mundo.um]}[caso]
    if caso == "conta arquivada":
        mundo.um.archived_at = datetime.now(UTC)
    await ligar_o_numero(db, mundo.canal, TEL, *fichas)
    todas = await _pessoa(db, make_user, 101, 102, 103)
    assert not await _ve(db, todas, mundo)
    assert await escopo.pode_o_zap(db, todas, mundo.canal.id) is False
    assert await escopo.pode_o_zap(db, mundo.dono, mundo.canal.id) is True


@pytest.mark.parametrize("pelo", ["sac_fone", "marca_id"])
async def test_o_numero_de_marca_e_so_do_admin_mesmo_com_conta(db, mundo, make_user, pelo):
    marca = Marca(
        nome="charlots", slug="charlots", sac_fone="11 90000-0001" if pelo == "sac_fone" else None
    )
    db.add(marca)
    await db.flush()
    await ligar_o_numero(
        db, mundo.canal, TEL, mundo.um, marca_id=marca.id if pelo == "marca_id" else None
    )
    assert not await _ve(db, await _pessoa(db, make_user, 101, 102, 103), mundo)


async def test_sem_equipe_nenhuma_conta_e_nenhum_numero(db, mundo, make_user, client, auth_as):
    """Vazio não é irrestrito aqui (ao contrário do `resolve_team_scope`)."""
    await ligar_o_numero(db, mundo.canal, TEL, mundo.um)
    ninguem = await _pessoa(db, make_user)
    s = await escopo.escopo_do_atendimento(db, ninguem)
    assert not s.unrestricted
    assert not (s.store_info_ids or s.integration_ids or s.canal_ids or s.platform_accounts)
    auth_as(ninguem)
    assert (await client.get(f"{URL}/conversas/{mundo.conversa.id}")).status_code == 404


# ── As caixinhas do grupo ────────────────────────────────────────────────────


async def test_sem_a_chave_ou_sem_a_caixa_nenhum_numero(db, mundo, make_user):
    await ligar_o_numero(db, mundo.canal, TEL, mundo.um)
    so_caixa = await _pessoa(db, make_user, 101, permissoes=CAIXA)
    so_zap = {"atendimento_zap": RESPONDE_ZAP["atendimento_zap"]}
    sem_caixa = await _pessoa(db, make_user, 101, permissoes=so_zap)
    for p in (so_caixa, sem_caixa):
        assert not await _ve(db, p, mundo)
        assert await escopo.pode_o_zap(db, p, mundo.canal.id) is False
        # As contas da Equipe continuam: a chave é só do Zap.
        assert mundo.um.id in (await escopo.escopo_do_atendimento(db, p)).store_info_ids


async def test_ver_mostra_e_so_editar_responde(db, mundo, make_user, client, auth_as):
    await ligar_o_numero(db, mundo.canal, TEL, mundo.um)
    ve = await _pessoa(db, make_user, 101, permissoes=VE_ZAP)
    responde = await _pessoa(db, make_user, 101)
    cid = str(mundo.conversa.id)

    auth_as(ve)
    d = (await client.get(f"{URL}/conversas/{cid}")).json()
    assert d["conversa"]["somente_leitura"] is True
    assert d["envio"]["pode_enviar"] is False
    assert d["envio"]["motivo"] == enviar.MOTIVO_ZAP_SO_ADMIN
    lista = (await client.get(f"{URL}/conversas", params={"plataforma": "whatsapp"})).json()
    assert [i["id"] for i in lista["itens"]] == [cid]
    with pytest.raises(EnvioRecusado) as e:
        await enviar.enviar_resposta(db, mundo.conversa, "Oi", user=ve)
    assert e.value.code == "zap_so_admin"
    assert mundo.graph.chamadas == []

    auth_as(responde)
    d = (await client.get(f"{URL}/conversas/{cid}")).json()
    assert d["conversa"]["somente_leitura"] is False and d["envio"]["pode_enviar"] is True
    r = await client.post(f"{URL}/conversas/{cid}/responder", json={"texto": "Oi"})
    assert r.status_code == 200, r.text
    assert len(mundo.graph.chamadas) == 1
    # A tela dos números continua só do administrador.
    assert (await client.get(f"{URL}/zap/numeros")).status_code == 404

    # Quem responde só responde nos números das contas dele.
    de_outra = await _pessoa(db, make_user, 102)
    auth_as(de_outra)
    r = await client.post(f"{URL}/conversas/{cid}/responder", json={"texto": "Oi"})
    assert r.status_code == 404
    with pytest.raises(EnvioRecusado):
        await enviar.enviar_resposta(db, mundo.conversa, "Oi", user=de_outra)


# ── O escopo guardado no pedido ──────────────────────────────────────────────


async def test_o_escopo_e_lido_uma_vez_por_pedido_e_nunca_de_outro(db, mundo, make_user):
    await ligar_o_numero(db, mundo.canal, TEL, mundo.um)
    um, dois = await _pessoa(db, make_user, 101), await _pessoa(db, make_user, 102)
    for p in (um, dois):
        await db.refresh(p)
    consultas: list[str] = []
    conexao = (await db.connection()).sync_connection

    def _conta(conn, cursor, sql, *_):
        consultas.append(sql)

    event.listen(conexao, "before_cursor_execute", _conta)
    try:
        primeiro = await escopo.escopo_do_atendimento(db, um)
        assert consultas
        consultas.clear()
        segundo = await escopo.escopo_do_atendimento(db, um)
        assert await escopo.pode_o_zap(db, um, mundo.canal.id)
        assert consultas == []
    finally:
        event.remove(conexao, "before_cursor_execute", _conta)
    assert primeiro == segundo
    # Quem recebe pode mexer no dele sem estragar o guardado.
    primeiro.canal_ids.clear()
    primeiro.store_info_ids.clear()
    assert (await escopo.escopo_do_atendimento(db, um)) == segundo
    # Outra pessoa na mesma sessão: o dela.
    assert (await escopo.escopo_do_atendimento(db, dois)).store_info_ids == {mundo.dois.id}
    # A equipe muda e grava: na transação seguinte já é a nova.
    um.sales_teams = [103]
    await db.commit()
    assert mundo.canal.id not in (await escopo.escopo_do_atendimento(db, um)).canal_ids
    # A conta muda de equipe e grava: o mesmo.
    mundo.um.sales_team = 103
    await db.commit()
    assert mundo.canal.id in (await escopo.escopo_do_atendimento(db, um)).canal_ids


# ── As contas arquivadas ─────────────────────────────────────────────────────


@pytest.mark.parametrize("ficam", [False, True])
async def test_a_conta_arquivada_so_entra_com_a_chave_do_codigo(
    db, mundo, make_user, monkeypatch, ficam
):
    """`ARQUIVADAS_DA_EQUIPE` (ligada, decisão do dono de 16/12/2026): a equipe vê o histórico da
    arquivada (o pedido do Bling e a ficha), e o número do Zap continua fora."""
    assert escopo.ARQUIVADAS_DA_EQUIPE is True
    monkeypatch.setattr(escopo, "ARQUIVADAS_DA_EQUIPE", ficam)
    mundo.um.archived_at, mundo.um.bling_store_id = datetime.now(UTC), "B1"
    await ligar_o_numero(db, mundo.canal, TEL, mundo.um)
    s = await escopo.escopo_do_atendimento(db, await _pessoa(db, make_user, 101))
    assert (mundo.um.id in s.store_info_ids) is ficam
    assert s.bling_store_ids == ({"B1"} if ficam else set())
    assert s.canal_ids == set() and s.platform_accounts == set()


# ── As Redes sociais ─────────────────────────────────────────────────────────


async def test_as_redes_so_com_a_chave_delas(db, mundo, make_user, client, auth_as):
    charlots = await _rede(db, "charlots", "instagram", "charlots_br")
    dm = await _dm(db, charlots, "charlots_br", "maria", cliente_ha=timedelta(hours=1))
    rede = AtendimentoCanal(
        plataforma="instagram", canal="comentario", externo_ref="rede:instagram:123"
    )
    db.add(rede)
    await db.commit()
    com = await _pessoa(db, make_user, 101, permissoes=VE_REDES)
    sem = await _pessoa(db, make_user, 101, permissoes=CAIXA)
    s = await escopo.escopo_do_atendimento(db, com)
    assert s.redes is True and not s.unrestricted and rede.id in s.canal_ids
    assert mundo.canal.id not in s.canal_ids
    s = await escopo.escopo_do_atendimento(db, sem)
    assert s.redes is False and rede.id not in s.canal_ids

    # O Direct (nem conversa do banco, nem conta): a lista, o detalhe e o total da barra.
    direct = f"{instagram.PREFIXO_ID}{dm.id}"
    for pessoa, ve in ((com, True), (sem, False)):
        auth_as(pessoa)
        r = await client.get(f"{URL}/conversas", params={"plataforma": "instagram"})
        assert [i["id"] for i in r.json()["itens"]] == ([direct] if ve else [])
        r = await client.get(f"{URL}/conversas/{direct}")
        assert r.status_code == (200 if ve else 404)
        r = (await client.get(f"{URL}/resumo")).json()
        insta = [p["aguardando"] for p in r["plataformas"] if p["plataforma"] == "instagram"]
        assert sum(insta) == (1 if ve else 0)
        # Ver as redes não é responder: o Direct segue só leitura.
        r = await client.post(f"{URL}/conversas/{direct}/responder", json={"texto": "oi"})
        assert r.status_code in (403, 409)
