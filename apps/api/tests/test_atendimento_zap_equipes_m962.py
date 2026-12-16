# ruff: noqa: F811 — as fixtures vêm do apoio do Zap
"""O Zap pelo grupo (M-981, 16/12/2026; antes, M-962) e as Redes sociais pelo grupo (M-962).

M-981, o dono: "quando o campo zap estiver liberado no cadastro do grupo do usuario, libere todos os
zap sem restrição". Até então (M-962) cada pessoa via só os números das contas das Equipes dela.

O que não pode falhar:
  • com `atendimento_zap` Ver (e a Caixa), TODOS os números ligados à Meta, de qualquer conta ou
    equipe, de marca, sem conta, de conta sem equipe ou arquivada; também quem não tem equipe (as
    contas continuam pela equipe: sem equipe, nenhuma conta);
  • o número sem Meta (sem canal) não tem conversa e fica só do administrador no resumo;
  • Ver vê, Editar responde (em todos); sem a chave, ou sem a Caixa, nenhum;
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


# ── Com a chave, todos os números (M-981) ────────────────────────────────────


@pytest.mark.parametrize(
    "caso",
    [
        "conta de uma equipe",
        "contas de duas equipes",
        "sem conta",
        "conta sem equipe",
        "conta arquivada",
        "marca pelo sac_fone",
        "marca pelo marca_id",
    ],
)
async def test_com_a_chave_ve_o_numero_de_qualquer_conta_ou_equipe(db, mundo, make_user, caso):
    """Antes (M-962) o número era só das equipes das contas dele no Celular, e o de marca, sem
    conta, de conta sem equipe ou arquivada era só do administrador. Agora é de todos com a
    chave."""
    marca_id = None
    if caso.startswith("marca"):
        marca = Marca(
            nome="charlots",
            slug="charlots",
            sac_fone="11 90000-0001" if caso == "marca pelo sac_fone" else None,
        )
        db.add(marca)
        await db.flush()
        marca_id = marca.id if caso == "marca pelo marca_id" else None
    if caso == "conta arquivada":
        mundo.um.archived_at = datetime.now(UTC)
    fichas = {
        "contas de duas equipes": [mundo.um, mundo.dois],
        "sem conta": [],
        "conta sem equipe": [mundo.sem],
    }.get(caso, [mundo.um])
    await ligar_o_numero(db, mundo.canal, TEL, *fichas, marca_id=marca_id)
    pessoas = [await _pessoa(db, make_user, *e) for e in ((101,), (102,), (103,), (101, 103), ())]
    assert [await _ve(db, p, mundo) for p in pessoas] == [True] * len(pessoas)
    for p in pessoas:
        assert await escopo.pode_o_zap(db, p, mundo.canal.id) is True
    assert await escopo.pode_o_zap(db, mundo.dono, mundo.canal.id) is True


async def test_a_conta_ligada_na_tela_do_celular_nao_muda_nada(db, mundo, make_user):
    """O vínculo da grade (`cadastros_stores`) não escolhe mais quem vê: com a chave, todos."""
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
    assert await _ve(db, await _pessoa(db, make_user, 101), mundo)


async def test_sem_equipe_com_a_chave_ve_o_zap_e_nenhuma_conta(
    db, mundo, make_user, client, auth_as
):
    """O churchill (16/12/2026): grupo com Zap e sem Equipe não via nenhum número. Agora vê todos,
    e as contas continuam pela equipe (vazio não é irrestrito, ao contrário do
    `resolve_team_scope`). Sem a chave, sem equipe, nada."""
    await ligar_o_numero(db, mundo.canal, TEL, mundo.um)
    sem_equipe = await _pessoa(db, make_user)
    s = await escopo.escopo_do_atendimento(db, sem_equipe)
    assert not s.unrestricted
    assert s.canal_ids == {mundo.canal.id}
    assert not (s.store_info_ids or s.integration_ids or s.platform_accounts)
    auth_as(sem_equipe)
    assert (await client.get(f"{URL}/conversas/{mundo.conversa.id}")).status_code == 200
    ninguem = await _pessoa(db, make_user, permissoes=CAIXA)
    s = await escopo.escopo_do_atendimento(db, ninguem)
    assert not (s.store_info_ids or s.integration_ids or s.canal_ids or s.platform_accounts)
    auth_as(ninguem)
    assert (await client.get(f"{URL}/conversas/{mundo.conversa.id}")).status_code == 404


async def test_o_numero_sem_meta_fica_so_do_admin_e_o_resumo_traz_os_ligados(
    db, mundo, make_user, client, auth_as
):
    """O número sem canal (sem Meta, a linha cinza) não entra no escopo; o resumo da Caixa
    (WHATSAPP) traz para quem tem a chave TODOS os ligados, e o administrador vê os dois."""
    from tests import zap_apoio

    await ligar_o_numero(db, mundo.canal, TEL, mundo.um)
    _, _, sem_meta = await zap_apoio.cadastrar(
        db, pnid="999000111", display="+55 21 90000-0002", com_canal=False
    )
    db.add(Cadastro(tipo="fone", codigo="+55 21 90000-0002"))
    await db.commit()
    assert sem_meta.canal_id is None
    de_outra = await _pessoa(db, make_user, 102)
    assert (await escopo.escopo_do_atendimento(db, de_outra)).canal_ids == {mundo.canal.id}
    for pessoa, finais in ((de_outra, {"0001"}), (mundo.dono, {"0001", "0002"})):
        auth_as(pessoa)
        d = (await client.get(f"{URL}/resumo")).json()
        assert {z["final"] for z in d["whatsapp"]} == finais
        ligados = [z for z in d["whatsapp"] if z["ligado"]]
        assert [z["canal_id"] for z in ligados] == [str(mundo.canal.id)]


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

    # M-981: quem responde, responde em todos os números (de outra equipe e sem equipe também).
    for n, pessoa in enumerate((await _pessoa(db, make_user, 102), await _pessoa(db, make_user))):
        auth_as(pessoa)
        r = await client.post(f"{URL}/conversas/{cid}/responder", json={"texto": f"Oi {n}"})
        assert r.status_code == 200, r.text
    assert len(mundo.graph.chamadas) == 3
    # Só Ver, de outra equipe: vê e não responde.
    so_ve = await _pessoa(db, make_user, 102, permissoes=VE_ZAP)
    auth_as(so_ve)
    assert (await client.get(f"{URL}/conversas/{cid}")).json()["envio"]["pode_enviar"] is False
    with pytest.raises(EnvioRecusado):
        await enviar.enviar_resposta(db, mundo.conversa, "Oi", user=so_ve)


async def test_so_ver_nao_mexe_na_conversa_de_nenhum_numero(db, mundo, make_user, client, auth_as):
    """Revisão da M-981: com o Zap aberto a todos os números, quem só tem Ver (de outra equipe ou
    sem equipe) não fecha, não atribui, não põe etiqueta nem nota (403 somente_leitura) e a conversa
    fica igual; o "visto" continua. Quem responde mexe."""
    await ligar_o_numero(db, mundo.canal, TEL, mundo.um)
    cid = str(mundo.conversa.id)
    antes = (mundo.conversa.situacao, mundo.conversa.atribuido_a, mundo.conversa.etiqueta)
    for so_ve in (
        await _pessoa(db, make_user, 102, permissoes=VE_ZAP),
        await _pessoa(db, make_user, permissoes=VE_ZAP),
    ):
        auth_as(so_ve)
        for metodo, rota, corpo in (
            ("post", "notas", {"texto": "nota"}),
            ("post", "etiqueta", {"etiqueta": "reclamacao"}),
            ("patch", "", {"situacao": "fechada"}),
            ("patch", "", {"atribuido_a": str(so_ve.id)}),
        ):
            url = f"{URL}/conversas/{cid}" + (f"/{rota}" if rota else "")
            r = await getattr(client, metodo)(url, json=corpo)
            assert r.status_code == 403, (rota, corpo, r.text)
            assert r.json()["detail"]["code"] == enviar.RECUSA_SOMENTE_LEITURA
        assert (await client.post(f"{URL}/conversas/{cid}/visto")).status_code < 400
    await db.refresh(mundo.conversa)
    assert (mundo.conversa.situacao, mundo.conversa.atribuido_a, mundo.conversa.etiqueta) == antes
    assert mundo.graph.chamadas == []
    auth_as(await _pessoa(db, make_user, 102))
    r = await client.post(f"{URL}/conversas/{cid}/notas", json={"texto": "nota"})
    assert r.status_code == 201, r.text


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
    # A equipe muda e grava: na transação seguinte as contas já são as novas, e o Zap (M-981) não
    # depende da equipe.
    um.sales_teams = [103]
    await db.commit()
    s = await escopo.escopo_do_atendimento(db, um)
    assert s.store_info_ids == {mundo.tres.id, mundo.nome.id}
    assert mundo.canal.id in s.canal_ids
    # A permissão muda e grava: o Zap sai na transação seguinte.
    um.permissions = CAIXA
    await db.commit()
    assert mundo.canal.id not in (await escopo.escopo_do_atendimento(db, um)).canal_ids


# ── As contas arquivadas ─────────────────────────────────────────────────────


@pytest.mark.parametrize("ficam", [False, True])
async def test_a_conta_arquivada_so_entra_com_a_chave_do_codigo(
    db, mundo, make_user, monkeypatch, ficam
):
    """`ARQUIVADAS_DA_EQUIPE` (ligada, decisão do dono de 16/12/2026): a equipe vê o histórico da
    arquivada (o pedido do Bling e a ficha). O número do Zap não depende da conta (M-981)."""
    assert escopo.ARQUIVADAS_DA_EQUIPE is True
    monkeypatch.setattr(escopo, "ARQUIVADAS_DA_EQUIPE", ficam)
    mundo.um.archived_at, mundo.um.bling_store_id = datetime.now(UTC), "B1"
    await ligar_o_numero(db, mundo.canal, TEL, mundo.um)
    s = await escopo.escopo_do_atendimento(db, await _pessoa(db, make_user, 101))
    assert (mundo.um.id in s.store_info_ids) is ficam
    assert s.bling_store_ids == ({"B1"} if ficam else set())
    assert s.canal_ids == {mundo.canal.id} and s.platform_accounts == set()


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
    assert mundo.canal.id not in s.canal_ids  # VE_REDES sem a chave do Zap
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
