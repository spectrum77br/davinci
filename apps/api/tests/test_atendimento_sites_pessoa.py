# ruff: noqa: F401, F811 — fixtures compartilhadas da ponte, do carrinho e das rotas
"""Atendimento › Sites para quem NÃO é admin (01/12/2026).

O dono, 01/12/2026: o "cairo sa" (role user) precisa ver no Atendimento a área
Sites — o CHAT do carrinho dos sites e os e-mails/chamados dos 4 sites nas
caixas SAC e Laudo, NUNCA a Admin (tem e-mail interno) — e responder o
SAC/Laudo. A permissão é `atendimento_sites` (view vê, edit responde).

O que não pode falhar:
  • quem NÃO tem a permissão continua vendo 0 de sites: o chat do carrinho, a
    árvore dos sites, as contagens, os chamados e o "abrir por id" (404/403);
  • com view: o chat dos 2 sites (os canais "site:*" no /resumo e na lista), a
    árvore dos 4 sites só com SAC/Laudo, os números contados só nelas, o
    chamado SAC abre, o da Admin NÃO (lista, contagem, id), o "Marcar como
    resolvido" do carrinho funciona (o `_carrinho_ou_404` com o canal);
  • view sem edit não responde (409 `somente_leitura`, a tela só de leitura);
  • com edit responde o SAC (o Mac leva a resposta sem a pessoa ser leitora da
    caixa do Tuta nem ter `atendimento_email_operacao`) e NÃO responde a Admin;
    tirou a permissão antes do envio, o Mac recusa;
  • o admin igual a antes (as três caixas, responde a Admin);
  • revisão 01/12/2026: a caixa do chamado sai dos E-MAILS dele (o alias da
    conversa muda a cada e-mail) — o chamado que nasceu no admin@ não vira SAC
    pelo e-mail seguinte no sac@, e o SAC que recebe um e-mail no admin@ sai
    inteiro (a caixa SAC mostra o e-mail sem o link); só as marcas dos 4
    sites; Makisa sem alias: a Admin não abre pelo id; só ver não confere o
    envio; o Mac confere o e-mail do job.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.models import AtendimentoConversa, MailMailbox, User, UserRole
from app.services import mail_central
from app.services.atendimento import acesso, sites_pessoa
from tests.lojas_da_pessoa import dar_lojas
from tests.test_atendimento_carrinhos import (
    _carrinhos,
    carrinho,
    item,
    ligado,
    log,
    redis_falso,
    rodada,
    site,
)
from tests.test_atendimento_email_sites import (
    BREVO_C,
    _cena_da_barra,
    _lista,
    _sites,
)
from tests.test_atendimento_separa_email import URL
from tests.test_mail_ponte import _config, cena, conversa, entrar, meta_de, rodar
from tests.test_mail_responder import _jobs, _ligar_envio, _responder

pytestmark = pytest.mark.lojas_por_pessoa

EMAIL = f"{URL}/email"
# M-962: Sites, Redes sociais e Zap valem com a Caixa.
CAIXA = {"atendimento_caixa": {"view": True, "edit": False, "delete": False}}
VE = {**CAIXA, "atendimento_sites": {"view": True, "edit": False, "delete": False}}
RESPONDE = {**CAIXA, "atendimento_sites": {"view": True, "edit": True, "delete": False}}
# A lista /conversas?caixa=email pede a aba E-mail. Desde a M-732 (10/12/2026) a aba é só de
# administrador: a concessão antiga não abre mais a lista (os testes abaixo conferem o 403).
ABA = {"atendimento_email_aba": {"view": True}}


async def _pessoa(db, make_user, cena, permissoes: dict | None) -> User:
    """Um vendedor (não admin) com uma loja do cenário — e a permissão dos sites, se vier."""
    u = await make_user(role=UserRole.USER, permissions=permissoes or CAIXA)
    await dar_lojas(db, u, cena.ml)
    return u


async def _com_laudo(db, cena) -> str:
    """Um chamado de LAUDO na Charlots (a caixa Laudo, pelo tipo)."""
    mid = await entrar(
        db,
        cena.geral,
        pasta="*charlots",
        de=BREVO_C,
        para=["sac@charlots.com.br"],
        reply_to="maria@gmail.com",
        assunto="[CS-26-0042] Laudo de avaria aérea — LATAM — Maria",
        corpo="Nome completo: Maria\nVoo: LA 3456",
    )
    await rodar(db)
    return str(mid)


async def _conversas(db, ids: dict[str, str]) -> dict[str, str]:
    saida = {}
    for chave, mid in ids.items():
        meta = await meta_de(db, mid)
        if meta is not None and meta.conversa_id is not None:
            saida[chave] = str(meta.conversa_id)
    return saida


# ─────────────── puras ───────────────


def _user(role=UserRole.USER, permissoes=None, ativo=True):
    from app.models import UserStatus

    return User(
        role=role,
        status=UserStatus.ACTIVE if ativo else UserStatus.SUSPENDED,
        permissions=permissoes or {},
    )


def test_quem_ve_e_quem_responde_os_sites():
    assert acesso.CAIXAS_DOS_SITES_FORA_DO_ADMIN == frozenset({"sac", "laudo"})
    assert not acesso.ve_sites(_user())
    sem_a_caixa = {"atendimento_sites": RESPONDE["atendimento_sites"]}
    assert not acesso.ve_sites(_user(permissoes=sem_a_caixa))
    assert not acesso.responde_sites(_user(permissoes=sem_a_caixa))
    assert acesso.ve_sites(_user(permissoes=VE)) and not acesso.responde_sites(_user(permissoes=VE))
    assert acesso.responde_sites(_user(permissoes=RESPONDE))
    assert not acesso.ve_sites(_user(permissoes=RESPONDE, ativo=False))
    assert not acesso.responde_sites(_user(permissoes=RESPONDE, ativo=False))
    assert acesso.ve_sites(_user(UserRole.ADMIN)) and acesso.responde_sites(_user(UserRole.ADMIN))


def test_o_chamado_dos_sites_e_a_recusa_da_resposta():
    """A forma + a marca (puras); a caixa sai dos e-mails (o banco, testes abaixo)."""

    def chamado(marca, alias="sac@uranyx.com.br", tipo="sac"):
        return AtendimentoConversa(
            plataforma="site",
            canal="email",
            dados={"mail": {"alias": alias, "caixa": tipo, "marca": marca}},
        )

    sac = chamado("uranyx")
    laudo = chamado("charlots-park", "sac@charlots.com.br", "laudo")
    outra = chamado("poofy", "sac@poofy.com.br")
    assert sites_pessoa.e_chamado_dos_sites(sac) and sites_pessoa.e_chamado_dos_sites(laudo)
    # O sac@ de QUALQUER marca vira chamado de site (`rotear._rota_do_site`): só os 4 sites.
    assert not sites_pessoa.e_chamado_dos_sites(outra)
    assert sites_pessoa.MARCAS_DOS_SITES >= {"uranyx", "charlots", "charlots-park", "makisa"}
    # O carrinho do site não é chamado de e-mail.
    carrinho_ = AtendimentoConversa(plataforma="site", canal="carrinho", dados={})
    assert not sites_pessoa.e_chamado_dos_sites(carrinho_)
    ve, responde = _user(permissoes=VE), _user(permissoes=RESPONDE)
    assert sites_pessoa.recusa_da_resposta(ve, sac) == sites_pessoa.MOTIVO_SO_VE
    assert sites_pessoa.recusa_da_resposta(responde, sac) is None
    assert sites_pessoa.recusa_da_resposta(responde, outra) == sites_pessoa.MOTIVO_FORA_DOS_SITES
    # O e-mail respondido também: o que chegou no admin@ (ou sem o endereço) não sai.
    email_admin = SimpleNamespace(alias_recebido="admin@uranyx.com.br", tipo_caixa=None)
    email_sem_alias = SimpleNamespace(alias_recebido=None, tipo_caixa=None)
    email_sac = SimpleNamespace(alias_recebido="sac@uranyx.com.br", tipo_caixa=None)
    email_laudo = SimpleNamespace(alias_recebido="admin@charlots.com.br", tipo_caixa="laudo")
    assert sites_pessoa.recusa_da_resposta(responde, sac, email_admin) is not None
    assert sites_pessoa.recusa_da_resposta(responde, sac, email_sem_alias) is not None
    assert sites_pessoa.recusa_da_resposta(responde, sac, email_sac) is None
    assert sites_pessoa.recusa_da_resposta(responde, laudo, email_laudo) is None
    assert sites_pessoa.recusa_da_resposta(_user(UserRole.ADMIN), outra, email_admin) is None


# ─────────────── a árvore, as contagens e o "abrir por id" ───────────────


async def test_sem_a_permissao_continua_sem_os_sites(db, cena, client, make_user, auth_as):
    ids = await _cena_da_barra(db, cena)
    await _com_laudo(db, cena)
    conversas = await _conversas(db, ids)
    auth_as(await _pessoa(db, make_user, cena, None))
    assert await _sites(client) == {}
    for site_, grupo in (("uranyx", "sac"), ("uranyx", "admin"), ("charlots", "laudo")):
        r = await _lista(client, site_, grupo)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "email_do_site_fora_do_escopo"
    for chave in ("sac", "admin", "charlots"):
        assert (await client.get(f"{EMAIL}/lojas/emails/{ids[chave]}")).status_code == 404
        r = await client.get(f"{URL}/conversas/{conversas[chave]}")
        assert r.status_code == 404
    contagens = (await client.get(f"{EMAIL}/contagens")).json()
    assert contagens["chamados"] == 0 and sum(contagens["chamados_por_tipo"].values()) == 0


async def test_com_view_ve_so_sac_e_laudo_dos_4_sites(db, cena, client, make_user, auth_as):
    ids = await _cena_da_barra(db, cena)
    ids["laudo"] = await _com_laudo(db, cena)
    conversas = await _conversas(db, ids)
    auth_as(await _pessoa(db, make_user, cena, VE))
    sites = await _sites(client)
    assert set(sites) == {"uranyx", "charlots", "makisa", "7buyers"}
    for chave, s in sites.items():
        esperadas = ["sac", "laudo"] if chave == "charlots" else ["sac"]
        assert [x["chave"] for x in s["caixas"]] == esperadas, chave
        assert set(s["grupos"]) == set(esperadas) and "admin" not in s["grupos"]
    u, c = sites["uranyx"], sites["charlots"]
    assert u["grupos"]["sac"] == {
        "emails": 1,
        "abertas": 1,
        "aguardando": 1,
        "total": 1,
        "nao_lidas": 1,
    }
    assert u["emails_30d"] == 1, "a Admin não entra na soma"
    assert c["grupos"]["sac"]["emails"] == 1 and c["grupos"]["laudo"]["total"] == 1
    # As listas: SAC e Laudo abrem; a Admin, 403.
    r = await _lista(client, "uranyx", "sac")
    assert r.status_code == 200 and [i["id"] for i in r.json()["itens"]] == [ids["sac"]]
    r = await _lista(client, "charlots", "laudo")
    assert r.status_code == 200 and [i["id"] for i in r.json()["itens"]] == [ids["laudo"]]
    r = await _lista(client, "uranyx", "admin")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "email_do_site_fora_do_escopo"
    # O e-mail inteiro e a conversa pelo id: SAC e Laudo abrem; a Admin, 404.
    for chave in ("sac", "charlots", "laudo"):
        r = await client.get(f"{EMAIL}/lojas/emails/{ids[chave]}")
        assert r.status_code == 200, (chave, r.text)
        r = await client.get(f"{URL}/conversas/{conversas[chave]}")
        assert r.status_code == 200, (chave, r.text)
        r = await client.get(f"{EMAIL}/conversas/{conversas[chave]}/emails")
        assert r.status_code == 200 and r.json()["emails"], chave
    assert (await client.get(f"{EMAIL}/lojas/emails/{ids['admin']}")).status_code == 404
    assert (await client.get(f"{EMAIL}/lojas/emails/{ids['seguranca']}")).status_code == 404
    r = await client.get(f"{URL}/conversas/{conversas['admin']}")
    assert r.status_code == 404
    r = await client.get(f"{EMAIL}/conversas/{conversas['admin']}/emails")
    assert r.status_code == 404
    # As contagens dos chamados: SAC (2: Uranyx e Charlots) e Laudo (1); o Atacado da Admin, 0.
    contagens = (await client.get(f"{EMAIL}/contagens")).json()
    assert contagens["chamados"] == 3
    assert contagens["chamados_por_tipo"]["sac"] == 2
    assert contagens["chamados_por_tipo"]["laudo"] == 1
    assert contagens["chamados_por_tipo"]["atacado"] == 0


async def test_com_view_e_a_aba_a_lista_de_email_e_so_do_admin_m732(
    db, cena, client, make_user, auth_as
):
    """M-732 (10/12/2026): a lista de todos os e-mails dos sites é da aba E-mail, só de
    administrador — a concessão antiga da aba não abre. SAC e Laudo seguem pela barra da Caixa."""
    ids = await _cena_da_barra(db, cena)
    ids["laudo"] = await _com_laudo(db, cena)
    conversas = await _conversas(db, ids)
    pessoa = await _pessoa(db, make_user, cena, {**VE, "atendimento_email_aba": {"view": True}})
    auth_as(pessoa)
    r = await client.get(f"{URL}/conversas", params={"caixa": "email", "plataforma": "site"})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "aba_email_so_admin"
    r = await _lista(client, "charlots", "laudo")
    assert r.status_code == 200 and [i["id"] for i in r.json()["itens"]] == [ids["laudo"]]
    for chave in ("sac", "charlots", "laudo"):
        assert (await client.get(f"{URL}/conversas/{conversas[chave]}")).status_code == 200, chave
    assert (await client.get(f"{URL}/conversas/{conversas['admin']}")).status_code == 404


async def test_o_admin_igual_a_antes(db, cena, client, auth_as):
    ids = await _cena_da_barra(db, cena)
    conversas = await _conversas(db, ids)
    auth_as(cena.dono)
    sites = await _sites(client)
    assert [x["chave"] for x in sites["uranyx"]["caixas"]] == ["sac", "admin"]
    assert [x["chave"] for x in sites["charlots"]["caixas"]] == ["sac", "admin", "laudo"]
    assert sites["uranyx"]["grupos"]["admin"]["total"] == 1
    assert (await _lista(client, "uranyx", "admin")).status_code == 200
    assert (await client.get(f"{EMAIL}/lojas/emails/{ids['admin']}")).status_code == 200
    assert (await client.get(f"{URL}/conversas/{conversas['admin']}")).status_code == 200
    detalhe = (await client.get(f"{URL}/conversas/{conversas['admin']}")).json()
    assert detalhe["conversa"]["somente_leitura"] is False


# ─────────────── responder o SAC/Laudo ───────────────


@pytest.mark.parametrize("offline", [False, True])
async def test_view_sem_edit_nao_responde(db, cena, client, make_user, auth_as, offline):
    ids = await _cena_da_barra(db, cena)
    conversas = await _conversas(db, ids)
    await _ligar_envio(db, cena.geral)
    caixa = await db.get(MailMailbox, cena.geral.id)
    if offline:
        caixa.state, caixa.agent_can_send = "error", False
        await db.commit()
    auth_as(await _pessoa(db, make_user, cena, VE))
    cid = conversas["sac"]
    detalhe = (await client.get(f"{URL}/conversas/{cid}")).json()
    assert detalhe["conversa"]["somente_leitura"] is True
    assert detalhe["envio"]["pode_enviar"] is False
    assert detalhe["envio"]["codigo"] == "somente_leitura"
    painel = await client.get(f"{URL}/conversas/{cid}/painel")
    assert painel.status_code == 200
    assert painel.json()["envio_foto"]["pode"] is False
    assert painel.json()["envio_foto"]["codigo"] == "somente_leitura"
    previa = (await client.get(f"{EMAIL}/conversas/{cid}/previa")).json()
    assert not previa["aguardando_ponte"]
    assert previa["bloqueios"][0]["codigo"] == "somente_leitura"
    r = await _responder(client, cid, texto="Olá, Maria.")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "somente_leitura"
    assert await _jobs(db) == []
    # Só ver também não mexe na conversa (fechar, etiqueta, nota); o "visto" sim.
    r = await client.patch(f"{URL}/conversas/{cid}", json={"situacao": "fechada"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "somente_leitura"
    r = await client.post(f"{URL}/conversas/{cid}/notas", json={"texto": "ligar amanhã"})
    assert r.status_code == 403
    r = await client.post(f"{URL}/conversas/{cid}/etiqueta", json={"etiqueta": "pos_venda"})
    assert r.status_code == 403
    assert (await client.post(f"{URL}/conversas/{cid}/visto", json={})).status_code == 200


@pytest.mark.parametrize("offline", [False, True])
async def test_com_edit_responde_o_sac_e_nao_a_admin(db, cena, client, make_user, auth_as, offline):
    ids = await _cena_da_barra(db, cena)
    conversas = await _conversas(db, ids)
    await _ligar_envio(db, cena.geral)
    caixa = await db.get(MailMailbox, cena.geral.id)
    if offline:
        caixa.state, caixa.agent_can_send = "error", False
        await db.commit()
    pessoa = await _pessoa(db, make_user, cena, RESPONDE)
    auth_as(pessoa)
    cid = conversas["sac"]
    detalhe = (await client.get(f"{URL}/conversas/{cid}")).json()
    assert detalhe["conversa"]["somente_leitura"] is False
    previa = (await client.get(f"{EMAIL}/conversas/{cid}/previa")).json()
    assert previa["aguardando_ponte"] is offline
    assert (previa["de"], previa["para"]) == ("sac@uranyx.com.br", "maria@gmail.com")
    painel = await client.get(f"{URL}/conversas/{cid}/painel")
    assert painel.status_code == 200
    anexo = painel.json()["envio_foto"]
    assert anexo["pode"] is True, anexo
    assert anexo["pdf"] == "arquivo"
    assert anexo["legenda_obrigatoria"] is True and anexo["max_anexos"] == 5
    assert not any(b["codigo"] == "somente_leitura" for b in previa["bloqueios"])
    r = await client.post(f"{URL}/conversas/{cid}/notas", json={"texto": "ligar amanhã"})
    assert r.status_code == 201, r.text
    r = await _responder(client, cid, texto="Olá, Maria. Vamos trocar.")
    assert r.status_code == 200, r.text
    [job] = await _jobs(db)
    assert job.author_user_id == pessoa.id and job.status == "queued"
    if offline:
        assert await mail_central.lease(db, caixa) == []
        await _ligar_envio(db, cena.geral)
    # O Mac leva a resposta: a pessoa não é leitora da caixa do Tuta nem tem
    # `atendimento_email_operacao` — passa pela régua do chamado SAC do site.
    jobs = await mail_central.lease(db, await db.get(MailMailbox, cena.geral.id))
    assert [j["id"] for j in jobs] == [str(job.id)]
    # A Admin: nem abre (404), e o envio também não acha a conversa.
    r = await _responder(client, conversas["admin"], texto="Segue a tabela.")
    assert r.status_code == 404
    assert len(await _jobs(db)) == 1


async def test_o_mac_recusa_se_a_permissao_saiu_antes_do_envio(
    db, cena, client, make_user, auth_as
):
    ids = await _cena_da_barra(db, cena)
    conversas = await _conversas(db, ids)
    await _ligar_envio(db, cena.geral)
    pessoa = await _pessoa(db, make_user, cena, RESPONDE)
    auth_as(pessoa)
    r = await _responder(client, conversas["sac"], texto="Olá, Maria.")
    assert r.status_code == 200, r.text
    pessoa = await db.get(User, pessoa.id)
    pessoa.permissions = VE
    await db.commit()
    assert await mail_central.lease(db, await db.get(MailMailbox, cena.geral.id)) == []
    [job] = await _jobs(db)
    assert (job.status, job.error_code) == ("failed", "author_access_revoked")


async def test_o_admin_responde_a_admin_como_antes(db, cena, client, auth_as):
    ids = await _cena_da_barra(db, cena)
    conversas = await _conversas(db, ids)
    await _ligar_envio(db, cena.geral)
    auth_as(cena.dono)
    r = await _responder(client, conversas["admin"], texto="Segue a tabela.")
    assert r.status_code == 200, r.text
    jobs = await mail_central.lease(db, await db.get(MailMailbox, cena.geral.id))
    assert len(jobs) == 1


# ─────────────── o chat do carrinho ───────────────


async def _carrinho_aberto(site_, db):
    site_.responde("charlots", carrinhos_=[carrinho(itens=[item()])])
    site_.responde("uranyx", carrinhos_=[carrinho(lojista_id=77, itens=[item()])])
    await rodada(site_)
    [c] = await _carrinhos(db)
    return c


async def test_sem_a_permissao_nao_ve_o_carrinho(db, client, make_user, auth_as, site, cena):
    c = await _carrinho_aberto(site, db)
    auth_as(await _pessoa(db, make_user, cena, None))
    resumo = (await client.get(f"{URL}/resumo")).json()
    assert not [lj for lj in resumo["lojas"] if lj["plataforma"] == "site"]
    assert (await client.get(f"{URL}/conversas/{c.conversa_id}")).status_code == 404
    assert (await client.get(f"{URL}/conversas/{c.conversa_id}/carrinho")).status_code == 404
    r = await client.post(f"{URL}/carrinhos/{c.id}/resolvido", json={})
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "carrinho_nao_encontrado")


async def test_com_view_ve_o_chat_dos_2_sites_e_resolve(db, client, make_user, auth_as, site, cena):
    c = await _carrinho_aberto(site, db)
    auth_as(await _pessoa(db, make_user, cena, VE))
    resumo = (await client.get(f"{URL}/resumo")).json()
    refs = {lj["externo_ref"] for lj in resumo["lojas"] if lj["plataforma"] == "site"}
    assert refs == {"site:charlots", "site:uranyx"}
    assert "site" in {p["plataforma"] for p in resumo["plataformas"]}
    r = await client.get(f"{URL}/conversas", params={"externo_ref": "site:charlots"})
    assert r.status_code == 200 and [i["id"] for i in r.json()["itens"]] == [str(c.conversa_id)]
    assert (await client.get(f"{URL}/conversas/{c.conversa_id}")).status_code == 200
    assert (await client.get(f"{URL}/conversas/{c.conversa_id}/carrinho")).status_code == 200
    # "Marcar como resolvido": o carrinho pela conversa dele, com o canal do site.
    r = await client.post(f"{URL}/carrinhos/{c.id}/resolvido", json={})
    assert r.status_code == 200, r.text
    assert r.json()["carrinho"]["situacao"] == "resolvido"


async def test_o_chat_do_carrinho_segue_sem_resposta(db, client, make_user, auth_as, site, cena):
    """Decisão de produto (enviar.py): o carrinho não responde — para ninguém."""
    c = await _carrinho_aberto(site, db)
    auth_as(await _pessoa(db, make_user, cena, RESPONDE))
    detalhe = (await client.get(f"{URL}/conversas/{c.conversa_id}")).json()
    assert detalhe["envio"]["pode_enviar"] is False
    painel = await client.get(f"{URL}/conversas/{c.conversa_id}/painel")
    assert painel.status_code == 200
    assert painel.json()["envio_foto"]["pode"] is False
    assert painel.json()["envio_foto"]["codigo"] == "somente_leitura"
    r = await _responder(client, c.conversa_id, texto="Oi")
    assert r.status_code == 409


# ─────────────── revisão 01/12/2026: a caixa pelos E-MAILS do chamado ───────────────


async def test_makisa_so_o_sac_e_a_admin_sem_alias_nao_abre_pelo_id(
    db, cena, client, make_user, auth_as
):
    """Makisa/7buyers como em produção: a pasta sem categoria guarda o e-mail SEM o
    endereço que recebeu — o SQL não separa a Admin; quem segura o "abrir por id"
    é `_caixa_liberada_no_site` (pelo e-mail decifrado)."""
    from tests.test_atendimento_email_sites import _cena_da_makisa

    ids = await _cena_da_makisa(db, cena)
    auth_as(await _pessoa(db, make_user, cena, VE))
    mk = (await _sites(client))["makisa"]
    assert [x["chave"] for x in mk["caixas"]] == ["sac"]
    assert "admin" not in mk["grupos"] and mk["emails_30d"] == 1
    r = await _lista(client, "makisa", "sac")
    assert r.status_code == 200 and [i["id"] for i in r.json()["itens"]] == [ids["sac"]]
    assert (await _lista(client, "makisa", "admin")).status_code == 403
    r = await client.get(f"{EMAIL}/lojas/emails/{ids['sac']}")
    assert r.status_code == 200, r.text
    for chave in ("admin", "codigo"):
        r = await client.get(f"{EMAIL}/lojas/emails/{ids[chave]}")
        assert r.status_code == 404, (chave, r.text)


async def test_chamado_que_nasceu_no_admin_nao_vira_sac_pelo_ultimo_email(
    db, cena, client, make_user, auth_as
):
    """O Atacado chegou no admin@; a mesma cliente escreveu depois no sac@ com o
    protocolo: a ponte junta no MESMO chamado e troca o `dados.mail.alias` para o
    sac@ — o chamado NÃO passa para o SAC (tem e-mail da Admin): nada da linha do
    tempo do admin@ para quem não é admin."""
    ids = await _cena_da_barra(db, cena)
    conversas = await _conversas(db, ids)
    ids["sac_do_atacado"] = str(
        await entrar(
            db,
            cena.geral,
            pasta="*uranyx",
            de="compras@revenda.com.br",
            de_nome="João",
            para=["sac@uranyx.com.br"],
            assunto="Re: [UA-26-0045] Atacado — Revenda — Preço",
            corpo="Ainda aguardo a tabela.",
        )
    )
    await rodar(db)
    meta = await meta_de(db, ids["sac_do_atacado"])
    cid = conversas["admin"]
    assert str(meta.conversa_id) == cid, "a ponte juntou no chamado do admin@"
    conversa_ = await db.get(AtendimentoConversa, meta.conversa_id)
    await db.refresh(conversa_)
    assert conversa_.dados["mail"]["alias"] == "sac@uranyx.com.br"
    auth_as(await _pessoa(db, make_user, cena, {**RESPONDE, **ABA}))
    assert (await client.get(f"{URL}/conversas/{cid}")).status_code == 404
    assert (await client.get(f"{EMAIL}/conversas/{cid}/emails")).status_code == 404
    assert (await client.get(f"{EMAIL}/conversas/{cid}/previa")).status_code == 404
    assert (await _responder(client, cid, texto="Segue.")).status_code == 404
    # A lista inteira é da aba E-mail, só de admin (M-732); o SAC dele abre pelo id.
    r = await client.get(f"{URL}/conversas", params={"caixa": "email", "plataforma": "site"})
    assert r.status_code == 403, r.text
    assert (await client.get(f"{URL}/conversas/{conversas['sac']}")).status_code == 200
    contagens = (await client.get(f"{EMAIL}/contagens")).json()
    assert contagens["chamados_por_tipo"]["atacado"] == 0
    assert (await client.get(f"{EMAIL}/lojas/emails/{ids['admin']}")).status_code == 404
    # O e-mail do sac@ aparece na caixa SAC — como e-mail, sem o link do chamado.
    r = await _lista(client, "uranyx", "sac")
    item = next(i for i in r.json()["itens"] if i["id"] == ids["sac_do_atacado"])
    assert item["conversa_id"] is None and item["nao_lida"] is False
    assert item["aguardando_resposta"] is False and item["situacao"] is None
    r = await client.get(f"{EMAIL}/lojas/emails/{ids['sac_do_atacado']}")
    assert r.status_code == 200 and r.json()["conversa_id"] is None
    # O admin continua vendo tudo, com o link.
    auth_as(cena.dono)
    assert (await client.get(f"{URL}/conversas/{cid}")).status_code == 200
    r = await client.get(f"{EMAIL}/lojas/emails/{ids['sac_do_atacado']}")
    assert r.json()["conversa_id"] == cid


async def test_sac_que_recebe_email_no_admin_sai_para_quem_nao_e_admin(
    db, cena, client, make_user, auth_as
):
    """O SAC da Maria recebe um "Re: [US-…]" no admin@: o chamado inteiro sai do
    escopo (falha fechada), a caixa SAC não promete o link nem a bolinha, e a
    resposta que ele já tinha posto na fila o Mac recusa."""
    ids = await _cena_da_barra(db, cena)
    conversas = await _conversas(db, ids)
    await _ligar_envio(db, cena.geral)
    pessoa = await _pessoa(db, make_user, cena, RESPONDE)
    auth_as(pessoa)
    cid = conversas["sac"]
    r = await _responder(client, cid, texto="Olá, Maria.")
    assert r.status_code == 200, r.text
    ids["admin_da_maria"] = str(
        await entrar(
            db,
            cena.geral,
            pasta="*uranyx",
            de="maria@gmail.com",
            para=["admin@uranyx.com.br"],
            assunto="Re: [US-26-0123] SAC — A17 — Maria",
            corpo="Mandei também para o admin.",
        )
    )
    await rodar(db)
    meta = await meta_de(db, ids["admin_da_maria"])
    assert str(meta.conversa_id) == cid, "a ponte juntou no chamado SAC"
    assert (await client.get(f"{URL}/conversas/{cid}")).status_code == 404
    assert (await _responder(client, cid, texto="De novo.")).status_code == 404
    r = await _responder(client, cid, texto="De novo.", mail_message_id=ids["admin_da_maria"])
    assert r.status_code == 404
    u = (await _sites(client))["uranyx"]
    assert u["grupos"]["sac"]["total"] == 0 and u["grupos"]["sac"]["nao_lidas"] == 0
    item = next(i for i in (await _lista(client, "uranyx", "sac")).json()["itens"])
    assert item["id"] == ids["sac"] and item["conversa_id"] is None and not item["nao_lida"]
    # O Mac: a resposta posta antes do e-mail do admin@ não sai (o chamado tem Admin).
    assert await mail_central.lease(db, await db.get(MailMailbox, cena.geral.id)) == []
    [job] = await _jobs(db)
    assert (job.status, job.error_code) == ("failed", "author_access_revoked")


async def test_o_mac_confere_o_email_respondido_e_o_chamado(db, cena, client, make_user, auth_as):
    """`job_do_site_liberado` olha o e-mail DO JOB: de outro chamado (o da Admin) ou
    mudado à mão para um e-mail fora da conversa, não sai."""
    from app.models.mail import MailOutbox

    ids = await _cena_da_barra(db, cena)
    conversas = await _conversas(db, ids)
    await _ligar_envio(db, cena.geral)
    pessoa = await _pessoa(db, make_user, cena, RESPONDE)
    auth_as(pessoa)
    r = await _responder(client, conversas["sac"], texto="Olá, Maria.")
    assert r.status_code == 200, r.text
    [job] = await _jobs(db)
    autor = await db.get(User, pessoa.id)
    assert await sites_pessoa.job_do_site_liberado(db, job, autor)
    job = await db.get(MailOutbox, job.id)
    job.message_id = (await meta_de(db, ids["admin"])).message_id
    await db.flush()
    assert not await sites_pessoa.job_do_site_liberado(db, job, autor)
    await db.commit()
    assert await mail_central.lease(db, await db.get(MailMailbox, cena.geral.id)) == []
    [job] = await _jobs(db)
    assert (job.status, job.error_code) == ("failed", "author_access_revoked")


async def test_chamado_de_outra_marca_nao_entra(db, cena, client, make_user, auth_as):
    """O sac@ de QUALQUER marca vira chamado de site: só os 4 sites são da área Sites."""
    ids = await _cena_da_barra(db, cena)
    conversas = await _conversas(db, ids)
    c = await db.get(AtendimentoConversa, conversas["sac"])
    c.dados = {**c.dados, "mail": {**c.dados["mail"], "marca": "poofy"}}
    await db.commit()
    auth_as(await _pessoa(db, make_user, cena, {**RESPONDE, **ABA}))
    assert (await client.get(f"{URL}/conversas/{conversas['sac']}")).status_code == 404
    # A lista inteira é da aba E-mail, só de admin (M-732); pelo id, a outra marca não abre.
    r = await client.get(f"{URL}/conversas", params={"caixa": "email", "plataforma": "site"})
    assert r.status_code == 403, r.text
    assert (await client.get(f"{URL}/conversas/{conversas['charlots']}")).status_code == 200


async def test_so_ver_nao_confere_o_envio_nem_descarta(db, cena, client, make_user, auth_as):
    from app.models import AtendimentoMensagem
    from app.services.atendimento.constantes import MSG_REVISAR

    ids = await _cena_da_barra(db, cena)
    conversas = await _conversas(db, ids)
    await _ligar_envio(db, cena.geral)
    auth_as(await _pessoa(db, make_user, cena, RESPONDE))
    r = await _responder(client, conversas["sac"], texto="Olá, Maria.")
    assert r.status_code == 200, r.text
    mid = r.json()["mensagem"]["id"]
    m = await db.get(AtendimentoMensagem, mid)
    m.status = MSG_REVISAR
    await db.commit()
    auth_as(await _pessoa(db, make_user, cena, VE))
    r = await client.post(f"{URL}/mensagens/{mid}/conferir", json={"saiu": False})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "somente_leitura"
    m = await db.get(AtendimentoMensagem, mid)
    await db.refresh(m)
    assert m.status == MSG_REVISAR
