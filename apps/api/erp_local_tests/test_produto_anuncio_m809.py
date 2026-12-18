"""M-809 (12/12/2026, Prévia 148): Estoque › Produto x Anúncio — o nome da conta embaixo de cada
plataforma vem do Cadastros › Contas (a cópia `contas_cadastro`), não do nome da integração.

(a) a conta do cadastro cuja coluna Integração é essa integração (também arquivada);
(b) sem ela, a conta NÃO arquivada da mesma plataforma com o mesmo nome, sem diferenciar maiúscula
    (o 'mercadolivre' do cadastro vale como ml e o 'tiktokshop' como tiktok);
(c) sem nenhuma, o nome da integração, como antes.
Duas contas com nomes diferentes no (a) ou no (b): o nome de antes. Sem os espaços das pontas; A–Z
refeito. Só a resposta da Produto x Anúncio muda: a aba Anúncios continua com o nome da integração.
A cópia sem a lista (a de antes, enquanto o ERP é publicado) deixa tudo como antes. Só dados falsos.
"""

import pytest
from test_anuncios import FIELDS, _row, add, by_key, capture, integration, link, load, product

from app.erp_local import listings
from app.erp_local import reference as erp_reference

CF_POOFY, CF_VR = "i-cf-poofy", "i-cf-vr"
ML_POOFY, ML_KFA = "i-ml-poofy", "i-ml-kfa"
SH_BARBOSA, SH_LUCAS, SH_FIORE, SH_ATV = "i-sh-barbosa", "i-sh-lucas", "i-sh-fiore", "i-sh-atv"
TT_MINI, TT_POOFY, TM_BARBOSA, AM_VR = "i-tt-mini", "i-tt-poofy", "i-tm-barbosa", "i-am-vr"
MG_DOIS = "i-mg-dois"


def conta(cid, platform, name, integration_id=None, archived=False):
    return _row(
        "contas_cadastro",
        id=cid,
        platform=platform,
        name=name,
        integration_id=integration_id,
        archived=archived,
    )


def integracoes():
    return [
        integration(CF_POOFY, "carrefour", "Carrefour Poofy"),
        integration(CF_VR, "carrefour", "Carrefour VR"),
        integration(ML_POOFY, "ml", "Poofy"),
        integration(ML_KFA, "ml", " kfa "),
        integration(SH_BARBOSA, "shopee", "Barbosa"),
        integration(SH_LUCAS, "shopee", "Lucas MEI"),
        integration(SH_FIORE, "shopee", "Fiore"),
        integration(SH_ATV, "shopee", "ATV"),
        integration(TT_MINI, "tiktok", "Mini"),
        integration(TT_POOFY, "tiktok", "Poofy"),
        integration(TM_BARBOSA, "temu", "Barbosa"),
        integration(AM_VR, "amazon", "VR"),
        integration(MG_DOIS, "magalu", "Duas"),
    ]


def cadastro():
    return [
        # (a) pela coluna Integração: o nome do cadastro, sem os espaços das pontas.
        conta("c01", "carrefour", "poofy", CF_POOFY),
        conta("c02", "carrefour", "VR ", CF_VR),
        # (b) 'mercadolivre' do cadastro = ml.
        conta("c03", "mercadolivre", "poofy"),
        # Já igual (kfa): continua kfa.
        conta("c04", "ml", "kfa", ML_KFA),
        # (b) só maiúscula.
        conta("c05", "shopee", "barbosa"),
        conta("c06", "shopee", "lucas mei"),
        conta("c07", "temu", "barbosa"),
        # (b) arquivada não entra: a Mini do TikTok fica "Mini".
        conta("c08", "tiktok", "mini", archived=True),
        # (b) 'tiktokshop' = tiktok.
        conta("c09", "tiktokshop", "poofy"),
        # (b) duas contas ativas, nomes diferentes só na maiúscula: não dá para saber, fica "Fiore".
        conta("c10", "shopee", "fiore"),
        conta("c11", "shopee", "FIORE"),
        # (b) outra plataforma com o mesmo nome não vale: a ATV da Shopee fica "ATV".
        conta("c12", "tiktok", "atv"),
        # (a) duas contas para a mesma integração, nomes diferentes: o nome de hoje ("Duas").
        conta("c13", "magalu", "uma", MG_DOIS),
        conta("c14", "magalu", "outra", MG_DOIS),
        # (a) arquivada também vale; e uma conta sem nome não conta.
        conta("c15", "amazon", "vr amazon", AM_VR, archived=True),
        conta("c16", "amazon", "  ", AM_VR),
    ]


@pytest.fixture
def pxa(erp):
    add(erp, "dg088.ci", 10)
    platform = {i["id"]: i["platform"] for i in integracoes()}
    links = [
        link(f"l{n}", "p1", iid, platform[iid], f"E{n}", None, external_sku="dg088.ci")
        for n, iid in enumerate(platform)
    ]
    load(
        erp,
        products=[product("p1", "dg088.ci")],
        integrations=integracoes(),
        links=links,
        contas_cadastro=cadastro(),
    )
    return erp


def nomes(reply):
    return {c["integration_id"]: c["conta"] for c in reply["contas"]}


def test_m809_the_copy_brings_every_account_of_the_register_with_its_integration():
    assert erp_reference.FIELDS["contas_cadastro"] == {
        "id",
        "platform",
        "name",
        "integration_id",
        "bling_store_id",  # M-970
        "codigo_vinculo",  # M-1005
        "archived",
    }
    assert "contas_cadastro" in listings.KINDS
    sql = erp_reference.reference_query()
    assert "'contas_cadastro',(SELECT coalesce(json_agg(t),'[]') FROM (" in sql
    bloco = sql.split("'contas_cadastro',", 1)[1].split("'priorities',", 1)[0]
    assert "FROM davinci.store_info i ORDER BY i.id" in bloco, "todas: com e sem equipe, arquivadas"
    for segredo in ("password", "email", "cnpj", "address", "phone", "user_id"):
        assert segredo not in bloco
    # Uma conta com um campo fora da projeção: a cópia inteira é recusada.
    good = capture(contas_cadastro=[conta("c1", "ml", "x")])
    assert erp_reference.validate_reference(good)["contas_cadastro"][0]["name"] == "x"
    bad = capture(contas_cadastro=[{**conta("c1", "ml", "x"), "email": "a@b"}])
    with pytest.raises(Exception, match="projeção"):
        erp_reference.validate_reference(bad)
    sem = capture()
    del sem["contas_cadastro"]
    with pytest.raises(Exception, match="Formato"):
        erp_reference.validate_reference(sem)


def test_m809_the_account_name_comes_from_the_register_by_the_rules(pxa):
    reply = listings.produto_anuncio(pxa)
    assert nomes(reply) == {
        CF_POOFY: "poofy",
        CF_VR: "VR",
        ML_POOFY: "poofy",
        ML_KFA: "kfa",
        SH_BARBOSA: "barbosa",
        SH_LUCAS: "lucas mei",
        SH_FIORE: "Fiore",
        SH_ATV: "ATV",
        TT_MINI: "Mini",
        TT_POOFY: "poofy",
        TM_BARBOSA: "barbosa",
        AM_VR: "vr amazon",
        MG_DOIS: "Duas",
    }
    # Só o nome muda: o resto de cada conta e as linhas, como antes.
    assert {c["integration_id"]: c["plataforma"] for c in reply["contas"]} == {
        i["id"]: i["platform"] for i in integracoes()
    }
    assert set(reply["contas"][0]) == {"integration_id", "conta", "plataforma", "equipe"}
    linha = next(r for r in reply["rows"] if r["base"] == "dg088")
    assert set(linha["contas"]) == {i["id"] for i in integracoes()}
    # A–Z pela plataforma (o Nome do cadastro Plataforma) e depois pelo nome novo.
    nome_plat = {p["id"]: p["nome"] for p in reply["plataformas"]}
    ordem = [(nome_plat[c["plataforma"]], c["conta"]) for c in reply["contas"]]
    assert ordem == sorted(ordem, key=lambda pc: (listings._az(pc[0]), listings._az(pc[1])))
    shopee = [c["conta"] for c in reply["contas"] if c["plataforma"] == "shopee"]
    assert shopee == ["ATV", "barbosa", "Fiore", "lucas mei"]


def test_m809_the_anuncios_tab_keeps_the_integration_name(pxa):
    listings.produto_anuncio(pxa)
    rows = by_key(pxa)
    assert {r["conta"] for r in rows.values() if r["integration_id"] == CF_POOFY} == {
        "Carrefour Poofy"
    }
    reply = listings.anuncios(pxa, todas=True, situacao=",".join(listings.SITUATIONS))
    # O filtro Contas e o Atualizar da aba Anúncios: os nomes das integrações, como antes.
    assert {c["nome"] for c in reply["contas"]} >= {"Carrefour Poofy", "Carrefour VR", "Barbosa"}
    visiveis = {a["integration_id"]: a["conta"] for a in reply["contas_visiveis"]}
    assert visiveis[CF_POOFY] == "Carrefour Poofy" and visiveis[SH_BARBOSA] == "Barbosa"


def test_m809_a_copy_without_the_register_keeps_the_names_of_before(erp):
    add(erp, "dg088.ci", 10)
    load(
        erp,
        products=[product("p1", "dg088.ci")],
        integrations=integracoes(),
        links=[link("l1", "p1", CF_POOFY, "carrefour", "E1", None, external_sku="dg088.ci")],
    )
    assert nomes(listings.produto_anuncio(erp))[CF_POOFY] == "Carrefour Poofy"
    assert nomes(listings.produto_anuncio(erp))[SH_BARBOSA] == "Barbosa"
    assert nomes(listings.produto_anuncio(erp))[ML_KFA] == "kfa"


def test_m809_a_new_copy_changes_the_names(erp):
    add(erp, "dg088.ci", 10)
    base = {"products": [product("p1", "dg088.ci")], "integrations": integracoes()}
    load(erp, **base)
    assert nomes(listings.produto_anuncio(erp))[CF_VR] == "Carrefour VR"
    load(erp, **base, contas_cadastro=[conta("c02", "carrefour", "VR", CF_VR)])
    assert nomes(listings.produto_anuncio(erp))[CF_VR] == "VR"
    assert FIELDS["contas_cadastro"] == erp_reference.FIELDS["contas_cadastro"]
