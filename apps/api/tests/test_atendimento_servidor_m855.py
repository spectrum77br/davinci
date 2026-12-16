# ruff: noqa: S105, S106, F811, E501  (segredos de teste; fixtures do apoio do Zap; frases dos casos)
"""M-855 (S, Harry 13/12/2026, Prévia 152): o servidor e os dados novos do Atendimento.

O que se garante (os CONFERIR do texto, com dados de mentira no formato da produção):
- a carga da 0639 roda de verdade no schema de teste: flags (charlots sim, locagil não, "charlots park"
  não), sac@charlotscom.br → sac@charlots.com.br, a lista de e-mails SEM o login (uranyx sem
  assessoriaempresa, 7buyers sem gabrieli), os domínios do charlots park numa lista de 3, uma linha
  do Zap por telefone (1532 sem Meta = counhago; 3440 = poofy; 2124 e 0779 vazios), o símbolo das 6
  redes (passa pela MESMA conferência do upload), cópia do valor antigo no `_bkp_1412`, nada apagado,
  e rodar de novo não muda nada;
- o Zap: as linhas com as opções do Celular (0424: jlas2, atv, minas, poofy), poofy no 0424 recusado
  "já usado no final 3440", upload no 0710 (número de marca) recusado, o nome vai para o
  `nome_na_barra` e o `verified_name` não muda; só administrador (404 para os outros);
- o endereço público serve SÓ a imagem (sem login), e o mesmo 404 para "não existe" e "sem imagem";
- marcas: emails/dominios/atendimento_sites (tirar a caixa da lista: test_marcas_m874), o logo próprio vira o
  endereço público; a assinatura só muda quando a marca tem logo próprio;
- o /resumo só ACRESCENTA: contas (ativas e arquivadas), nao_lidas_arquivadas, redes, sites (sem o
  login), whatsapp (todos os telefones); a falha do pedaço novo não derruba o resumo.
Nada aqui fala com a Meta.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import select, text

from app.models import (
    AtendimentoZapNumero,
    Cadastro,
    CadastroTipo,
    Marca,
    MarcaEmail,
    RedeSocial,
    StoreInfo,
    User,
    UserRole,
)
from app.models.atendimento_zap_linha import AtendimentoZapLinha
from app.models.rede_social_cadastro import RedeSocialCadastro
from app.routers.plataformas import tipo_do_simbolo
from app.services import assinatura_email
from app.services.atendimento import carga_1412, resumo_origens
from tests.conftest import TEST_SCHEMA
from tests.lojas_da_pessoa import VE_REDES
from tests.zap_apoio import cadastrar, zap  # noqa: F401  (fixture: zap)

pytestmark = pytest.mark.asyncio

ZAP = "/api/atendimento/zap"
# M-959 (16/12/2026): a Caixa do Atendimento pelo grupo.
CAIXA = {"atendimento_caixa": {"view": True}}
PODE_TUDO = {
    **CAIXA,
    "atendimento": {"view": True, "edit": True, "delete": True},
    "marcas": {"view": True, "edit": True, "delete": False},
    "redes_sociais": {"view": True, "edit": True, "delete": False},
    "email_padroes": {"view": True, "edit": True, "delete": False},
}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
SEIS = [
    ("instagram", "Instagram"),
    ("facebook", "Facebook"),
    ("twitter", "X (Twitter)"),
    ("tiktok", "TikTok"),
    ("youtube", "YouTube"),
    ("shopee", "Shopee Vídeo"),
]
# Os telefones do Celular como a produção guarda ("11930000710"); os 3 primeiros têm Meta.
CELULAR = {
    "0710": "11930000710",
    "3440": "11930003440",
    "0424": "11951090424",
    "1532": "11930001532",
    "2124": "11930002124",
    "0779": "11930000779",
    "7003": "11983517003",
    "0005": "11930000005",
    "0970": "11930000970",
}
META = {"0710": "+55 11 93000-0710", "3440": "+55 11 93000-3440", "0424": "+55 11 95109-0424"}


def _arquivo(conteudo: bytes, nome: str = "simbolo.png", tipo: str = "image/png") -> dict:
    return {"file": (nome, conteudo, tipo)}


@pytest_asyncio.fixture
async def admin(make_user, auth_as):
    u = await make_user(permissions=PODE_TUDO, role=UserRole.ADMIN)
    auth_as(u)
    return u


@pytest.fixture
def zap_aberto(zap, monkeypatch):
    monkeypatch.setattr(zap.settings, "atendimento_usuarios", "")
    return zap


async def _cena(db, admin) -> dict:
    """As marcas, as caixas, o Celular, os 3 números da Meta, as contas e as 6 redes."""
    for t in ("marcas", "marca_emails", "atendimento_zap_numeros"):
        await db.execute(text(f"DROP TABLE IF EXISTS {t}_bkp_1412"))
    await db.execute(text("DELETE FROM redes_sociais_cadastro"))
    marcas = {
        "uranyx": Marca(
            nome="uranyx",
            slug="uranyx",
            email="assessoriaempresa@gmail.com",
            sac_email="sac@uranyx.com.br",
            sac_fone=CELULAR["7003"],
            dominio_br="uranyx.com.br",
        ),
        "charlots": Marca(
            nome="charlots",
            slug="poofy",
            sac_email="sac@poofy.com.br",
            sac_fone=CELULAR["0710"],
            dominio_br="charlots.com.br",
        ),
        "7buyers": Marca(
            nome="7buyers",
            slug="7buyers",
            email="gabrieli@gmail.com",
            sac_email="sac@7buyers.com.br",
            sac_fone=CELULAR["0970"],
        ),
        "locagil": Marca(nome="locagil", slug="locagil", sac_fone=CELULAR["0005"]),
        "charlots park": Marca(
            nome="charlots park",
            slug="charlots-park",
            dominio_br="charlotspark.com.br, charlotspark.com.br;charlotspark.net",
            dominio="CharlotsPark.com",
        ),
    }
    db.add_all(marcas.values())
    await db.flush()
    db.add_all(
        [
            MarcaEmail(marca_id=marcas["charlots"].id, tipo="sac", email="sac@charlotscom.br"),
            MarcaEmail(marca_id=marcas["uranyx"].id, tipo="sac", email="sac@uranyx.com.br"),
            MarcaEmail(marca_id=marcas["uranyx"].id, tipo="admin", email="admin@uranyx.com.br"),
        ]
    )
    for codigo in CELULAR.values():
        db.add(Cadastro(tipo=CadastroTipo.FONE, codigo=codigo))
    for ordem, (codigo, nome) in enumerate(SEIS, start=1):
        db.add(RedeSocialCadastro(codigo=codigo, nome=nome, ordem=ordem, ativo=True))
    for plataforma, conta in (("instagram", "charlots"), ("facebook", "charlots")):
        db.add(RedeSocial(marca_id=marcas["charlots"].id, plataforma=plataforma, conta=conta))
    db.add(RedeSocial(marca_id=marcas["locagil"].id, plataforma="instagram", conta="locagil"))
    # As contas do Cadastros › Contas com o telefone (as opções do nome no Zap). Uma por
    # plataforma por telefone, como a grade do Celular lê.
    contas = {
        "jlas2": StoreInfo(
            user_id=admin.id,
            platform="shopee",
            account_name="jlas2",
            phone=CELULAR["0424"],
            archived_at=datetime.now(UTC),
        ),
        "atv": StoreInfo(
            user_id=admin.id, platform="ml", account_name="atv", phone=CELULAR["0424"]
        ),
        "minas": StoreInfo(
            user_id=admin.id, platform="tiktok", account_name="minas", phone=CELULAR["0424"]
        ),
        "poofy0424": StoreInfo(
            user_id=admin.id, platform="amazon", account_name="poofy", phone=CELULAR["0424"]
        ),
        "poofy": StoreInfo(
            user_id=admin.id, platform="shopee", account_name="poofy", phone=CELULAR["3440"]
        ),
        "counhago": StoreInfo(
            user_id=admin.id, platform="shopee", account_name="counhago", phone=CELULAR["1532"]
        ),
    }
    db.add_all(contas.values())
    await db.commit()
    for i, display in enumerate(META.values()):
        await cadastrar(
            db,
            pnid=f"93000000000{i:04d}",
            display=display,
            nome_na_barra=None,
            com_canal=False,
        )
    numeros = (await db.scalars(select(AtendimentoZapNumero))).all()
    for n in numeros:
        n.verified_name = "Verificado Meta"
    await db.commit()
    return {"marcas": marcas, "contas": contas}


async def _carga(db) -> dict:
    resultado = await db.run_sync(lambda s: carga_1412.executar(s.connection(), TEST_SCHEMA))
    await db.commit()
    db.expire_all()
    # A carga mexeu por SQL: recarrega o que o teste e o login de mentira seguram.
    (await db.scalars(select(User))).all()
    (await db.scalars(select(Marca))).all()
    (await db.scalars(select(StoreInfo))).all()
    return resultado


async def _linha(db, fim: str) -> AtendimentoZapLinha:
    return (
        await db.scalars(
            select(AtendimentoZapLinha)
            .where(AtendimentoZapLinha.telefone == CELULAR[fim])
            .execution_options(populate_existing=True)
        )
    ).one()


# ============================================================ a carga da 0639


async def test_carga_faz_o_texto_guarda_o_antigo_e_rodar_de_novo_nao_muda(db, admin):
    cena = await _cena(db, admin)
    r = await _carga(db)

    # 1. flags pelo nome exato
    por_nome = {m.nome: m for m in (await db.scalars(select(Marca))).all()}
    assert {n for n, m in por_nome.items() if m.atendimento_redes} == {
        "7buyers",
        "charlots",
        "uranyx",
    }
    assert {n for n, m in por_nome.items() if m.atendimento_sites} == {"charlots", "uranyx"}
    assert not por_nome["locagil"].atendimento_redes
    assert not por_nome["charlots park"].atendimento_redes

    # 2. o e-mail errado, nas caixas (o sac_email da charlots é outro e fica)
    caixas = {(e.marca_id, e.tipo): e.email for e in (await db.scalars(select(MarcaEmail))).all()}
    assert caixas[(cena["marcas"]["charlots"].id, "sac")] == "sac@charlots.com.br"
    bkp = (
        (await db.execute(text("SELECT email FROM marca_emails_bkp_1412 ORDER BY email")))
        .scalars()
        .all()
    )
    assert "sac@charlotscom.br" in bkp

    # 3. a lista de e-mails SEM o login
    assert por_nome["uranyx"].emails == ["admin@uranyx.com.br", "sac@uranyx.com.br"]
    assert "assessoriaempresa@gmail.com" not in por_nome["uranyx"].emails
    assert por_nome["7buyers"].emails == ["sac@7buyers.com.br"]
    assert por_nome["charlots"].emails == ["sac@charlots.com.br", "sac@poofy.com.br"]
    assert por_nome["locagil"].emails == []

    # 4. os domínios numa lista
    assert por_nome["charlots park"].dominios == [
        "charlotspark.com",
        "charlotspark.com.br",
        "charlotspark.net",
    ]
    assert por_nome["uranyx"].dominios == ["uranyx.com.br"]

    # 5/6. uma linha por telefone, os nomes pelo final e o nome_na_barra dos ligados
    linhas = {x.telefone[-4:]: x for x in (await db.scalars(select(AtendimentoZapLinha))).all()}
    assert set(linhas) == set(CELULAR)
    assert linhas["1532"].nome == "counhago"
    assert linhas["3440"].nome == "poofy"
    assert linhas["2124"].nome is None and linhas["0779"].nome is None
    assert linhas["0424"].nome == "jlas2"
    numeros = {
        n.display_phone_number[-4:]: n
        for n in (await db.scalars(select(AtendimentoZapNumero))).all()
    }
    assert linhas["3440"].id == numeros["3440"].id  # o id do número ligado = o do número da Meta
    assert numeros["3440"].nome_na_barra == "poofy"
    assert numeros["0710"].nome_na_barra == "charlots"
    assert {n.verified_name for n in numeros.values()} == {"Verificado Meta"}
    barra_antes = (
        await db.execute(
            text(
                "SELECT count(*) FROM atendimento_zap_numeros_bkp_1412 WHERE nome_na_barra IS NULL"
            )
        )
    ).scalar()
    assert barra_antes == 3

    # 7. o símbolo das redes: o desenho passa pela MESMA conferência do upload
    redes = (
        await db.execute(text("SELECT codigo, simbolo, simbolo_mime FROM redes_sociais_cadastro"))
    ).all()
    assert len(redes) == 6
    for codigo, simbolo, mime in redes:
        assert mime == "image/svg+xml", codigo
        assert tipo_do_simbolo(bytes(simbolo)) == "image/svg+xml", codigo

    # o log: antes → depois; nada apagado
    assert r["antes"]["marcas"] == r["depois"]["marcas"] == 5
    assert r["antes"]["marca_emails"] == r["depois"]["marca_emails"] == 3
    assert r["antes"]["email_errado"] == 1 and r["depois"]["email_errado"] == 0
    assert r["depois"]["zap_linhas"] == 9
    assert r["depois"]["redes_com_simbolo"] == 6

    # rodar de novo não muda nada (e não sobrescreve a cópia)
    de_novo = await _carga(db)
    assert de_novo["antes"] == de_novo["depois"] == r["depois"]
    assert set(de_novo["feitos"].values()) == {0}
    bkp2 = (
        (await db.execute(text("SELECT email FROM marca_emails_bkp_1412 ORDER BY email")))
        .scalars()
        .all()
    )
    assert bkp2 == bkp


async def test_carga_em_banco_vazio_nao_quebra(db):
    await db.execute(text("DELETE FROM redes_sociais_cadastro"))
    await db.commit()
    r = await _carga(db)
    assert r["depois"]["zap_linhas"] == 0
    assert set(r["feitos"].values()) == {0}


def test_os_nomes_do_texto():
    assert len(carga_1412.NOMES_DOS_36) == 36
    assert carga_1412.NOMES_DOS_36["2124"] is None and carga_1412.NOMES_DOS_36["0779"] is None
    nomes = [n for n in carga_1412.NOMES_DOS_36.values() if n]
    assert len(nomes) == len(set(nomes))  # nome repetido seria recusado na tela
    assert set(carga_1412.DESENHO_DAS_REDES) == {c for c, _ in SEIS}


# ============================================================ o Zap


async def test_zap_as_linhas_as_opcoes_e_as_recusas(client, db, admin, zap_aberto, auth_as):
    await _cena(db, admin)
    await _carga(db)
    r = await client.get(f"{ZAP}/numeros")
    assert r.status_code == 200, r.text
    linhas = {x["final"]: x for x in r.json()["linhas"]}
    assert set(linhas) == set(CELULAR)
    assert linhas["1532"]["tem_meta"] is False and linhas["1532"]["nome"] == "counhago"
    assert linhas["3440"]["tem_meta"] is True and linhas["3440"]["nome"] == "poofy"
    assert linhas["2124"]["nome"] is None and linhas["2124"]["opcoes_nome"] == []
    assert linhas["1532"]["display_phone_number"] == "+55 11 93000-1532"
    opcoes = {o["nome"]: o["usado_no_final"] for o in linhas["0424"]["opcoes_nome"]}
    assert opcoes == {"atv": None, "jlas2": None, "minas": None, "poofy": "3440"}
    # número de marca: a opção é só a marca; o símbolo é o logo dela
    assert [o["nome"] for o in linhas["0710"]["opcoes_nome"]] == ["charlots"]
    assert linhas["0710"]["marca"]["nome"] == "charlots"
    assert linhas["0005"]["marca"]["logo_url"] is None  # locagil sem logo: o desenho do WhatsApp

    # poofy no 0424: "já usado no final 3440"
    r = await client.patch(f"{ZAP}/numeros/{linhas['0424']['id']}/nome", json={"nome": "poofy"})
    assert r.status_code == 409
    assert r.json()["detail"]["mensagem"] == "já usado no final 3440"
    # fora das opções
    r = await client.patch(f"{ZAP}/numeros/{linhas['0424']['id']}/nome", json={"nome": "qualquer"})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "nome_fora_das_opcoes"
    # trocar para atv: vai para o nome_na_barra; o verified_name não muda
    r = await client.patch(f"{ZAP}/numeros/{linhas['0424']['id']}/nome", json={"nome": " ATV "})
    assert r.status_code == 200 and r.json()["nome"] == "atv"
    n = (
        await db.scalars(
            select(AtendimentoZapNumero)
            .where(AtendimentoZapNumero.display_phone_number == META["0424"])
            .execution_options(populate_existing=True)
        )
    ).one()
    assert n.nome_na_barra == "atv" and n.verified_name == "Verificado Meta"
    # vazio pode repetir
    for fim in ("2124", "0779"):
        r = await client.patch(f"{ZAP}/numeros/{linhas[fim]['id']}/nome", json={"nome": ""})
        assert r.status_code == 200 and r.json()["nome"] is None

    # upload no 0710 (número de marca) recusado
    r = await client.put(f"{ZAP}/numeros/{linhas['0710']['id']}/simbolo", files=_arquivo(PNG))
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "numero_de_marca"
    # upload no 1532: o símbolo próprio, servido sem login
    r = await client.post(f"{ZAP}/numeros/{linhas['1532']['id']}/simbolo", files=_arquivo(PNG))
    assert r.status_code == 200, r.text
    caminho = r.json()["simbolo"]
    assert caminho.startswith(f"/api/publico/zap/{linhas['1532']['id']}/simbolo?v=")
    auth_as(None)  # a "aba anônima"
    img = await client.get(caminho)
    assert img.status_code == 200 and img.content == PNG
    assert img.headers["content-type"] == "image/png"
    assert img.headers["x-content-type-options"] == "nosniff"


async def test_zap_simbolo_recusa_svg_com_script_e_tira(client, db, admin, zap_aberto):
    await _cena(db, admin)
    await _carga(db)
    linha = await _linha(db, "1532")
    ruim = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    r = await client.put(
        f"{ZAP}/numeros/{linha.id}/simbolo", files=_arquivo(ruim, "x.svg", "image/svg+xml")
    )
    assert r.status_code == 415
    r = await client.put(f"{ZAP}/numeros/{linha.id}/simbolo", files=_arquivo(PNG))
    assert r.status_code == 200
    r = await client.delete(f"{ZAP}/numeros/{linha.id}/simbolo")
    assert r.status_code == 200 and r.json()["simbolo"] is None
    assert (await client.get(f"/api/publico/zap/{linha.id}/simbolo")).status_code == 404


async def test_zap_so_administrador(client, db, admin, zap_aberto, make_user, auth_as):
    await _cena(db, admin)
    await _carga(db)
    linha = await _linha(db, "1532")
    vendedor = await make_user(permissions=PODE_TUDO)
    auth_as(vendedor)
    # A régua das outras rotas do Zap: o GET cai na do Zap (404); a escrita, antes, na trava da
    # Caixa da fase de observação (403 "só leitura").
    r = await client.get(f"{ZAP}/numeros")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "zap_nao_encontrado"
    for r in (
        await client.patch(f"{ZAP}/numeros/{linha.id}/nome", json={"nome": "counhago"}),
        await client.put(f"{ZAP}/numeros/{linha.id}/simbolo", files=_arquivo(PNG)),
        await client.delete(f"{ZAP}/numeros/{linha.id}/simbolo"),
    ):
        assert r.status_code in (403, 404), r.status_code
    db.expire_all()
    assert (await _linha(db, "1532")).nome == "counhago"


async def test_telefone_novo_no_celular_ganha_linha_e_nenhum_some(client, db, admin, zap_aberto):
    await _cena(db, admin)
    await _carga(db)
    db.add(Cadastro(tipo=CadastroTipo.FONE, codigo="(11) 93000-9999"))
    await db.commit()
    await db.execute(text("DELETE FROM cadastros WHERE codigo = :c"), {"c": CELULAR["2124"]})
    await db.commit()
    r = await client.get(f"{ZAP}/numeros")
    finais = {x["final"]: x for x in r.json()["linhas"]}
    assert "9999" in finais and finais["9999"]["telefone"] == "11930009999"
    assert "2124" in finais and finais["2124"]["no_celular"] is False


# ============================================================ o endereço público


async def test_publico_so_a_imagem_e_o_mesmo_404(client, db, admin, auth_as):
    cena = await _cena(db, admin)
    uranyx = cena["marcas"]["uranyx"]
    assert (await client.get(f"/api/publico/marca/{uranyx.id}/logo")).status_code == 404
    r = await client.put(f"/api/marcas/{uranyx.id}/logo", files=_arquivo(PNG))
    assert r.status_code == 200, r.text
    logo_url = r.json()["logo_url"]
    assert logo_url.startswith(f"/api/publico/marca/{uranyx.id}/logo?v=")
    auth_as(None)
    img = await client.get(logo_url)  # a "aba anônima"
    assert img.status_code == 200 and img.content == PNG
    assert "default-src 'none'" in img.headers["content-security-policy"]
    assert img.headers["cache-control"].startswith("public")
    # o resto continua pedindo login
    assert (await client.get(f"/api/marcas/{uranyx.id}/logo")).status_code == 401
    # "não existe" e "sem imagem" = o mesmo 404, sem dado nenhum
    sem = await client.get(f"/api/publico/marca/{cena['marcas']['locagil'].id}/logo")
    nada = await client.get("/api/publico/marca/00000000-0000-0000-0000-000000000000/logo")
    torto = await client.get("/api/publico/marca/abc/logo")
    assert sem.status_code == nada.status_code == 404
    assert sem.json() == nada.json() == {"detail": {"code": "sem_imagem"}}
    assert torto.status_code in (404, 422)
    rede = await client.get("/api/publico/rede/00000000-0000-0000-0000-000000000000/simbolo")
    assert rede.status_code == 404


async def test_simbolo_da_rede_troca_e_tira(client, db, admin, make_user, auth_as):
    await _cena(db, admin)
    rid = (
        await db.execute(text("SELECT id FROM redes_sociais_cadastro WHERE codigo = 'tiktok'"))
    ).scalar()
    r = await client.put(f"/api/redes-sociais-cadastro/{rid}/simbolo", files=_arquivo(PNG))
    assert r.status_code == 200, r.text
    assert r.json()["simbolo"].startswith(f"/api/publico/rede/{rid}/simbolo?v=")
    lista = (await client.get("/api/redes-sociais-cadastro")).json()
    itens = lista if isinstance(lista, list) else lista.get("items") or lista.get("redes")
    assert any(i["codigo"] == "tiktok" and i["simbolo"] for i in itens)
    r = await client.delete(f"/api/redes-sociais-cadastro/{rid}/simbolo")
    assert r.status_code == 200 and r.json()["simbolo"] is None
    # quem só vê não troca
    ve = await make_user(permissions={"redes_sociais": {"view": True, "edit": False}})
    auth_as(ve)
    assert (
        await client.put(f"/api/redes-sociais-cadastro/{rid}/simbolo", files=_arquivo(PNG))
    ).status_code == 403
    assert (
        await client.put(
            "/api/redes-sociais-cadastro/00000000-0000-0000-0000-000000000000/simbolo",
            files=_arquivo(PNG),
        )
    ).status_code in (403, 404)


# ============================================================ marcas


async def test_marcas_listas(client, db, admin):
    cena = await _cena(db, admin)
    await _carga(db)
    uranyx = cena["marcas"]["uranyx"]
    lista = (await client.get("/api/marcas")).json()
    itens = lista if isinstance(lista, list) else lista["items"]
    u = next(m for m in itens if m["nome"] == "uranyx")
    assert u["emails"] == ["admin@uranyx.com.br", "sac@uranyx.com.br"]
    assert {e["email"]: e["caixa"] for e in u["emails_caixa"]} == {
        "admin@uranyx.com.br": "admin",
        "sac@uranyx.com.br": "sac",
    }
    assert u["atendimento_sites"] is True and u["dominios"] == ["uranyx.com.br"]
    assert u["logo_url"]  # o fixo da assinatura de hoje
    park = next(m for m in itens if m["nome"] == "charlots park")
    assert len(park["dominios"]) == 3

    # incluir um e-mail novo e um domínio
    r = await client.patch(
        f"/api/marcas/{uranyx.id}",
        json={
            "emails": ["admin@uranyx.com.br", "sac@uranyx.com.br", "Vendas@Uranyx.com.br"],
            "dominios": ["uranyx.com.br", "Uranyx.com"],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["emails"] == [
        "admin@uranyx.com.br",
        "sac@uranyx.com.br",
        "vendas@uranyx.com.br",
    ]
    assert r.json()["dominios"] == ["uranyx.com", "uranyx.com.br"]
    # None não mexe
    r = await client.patch(f"/api/marcas/{uranyx.id}", json={"atendimento_sites": False})
    assert r.status_code == 200 and r.json()["atendimento_sites"] is False
    assert r.json()["dominios"] == ["uranyx.com", "uranyx.com.br"]
    # e-mail torto: 422
    r = await client.patch(f"/api/marcas/{uranyx.id}", json={"emails": ["sem-arroba"]})
    assert r.status_code == 422


async def test_flag_das_redes_na_grade(client, db, admin):
    cena = await _cena(db, admin)
    locagil = cena["marcas"]["locagil"]
    r = await client.patch(f"/api/redes-sociais/marca/{locagil.id}", json={"atendimento": True})
    assert r.status_code == 200, r.text
    await db.refresh(locagil)
    assert locagil.atendimento_redes is True
    r = await client.patch(f"/api/redes-sociais/marca/{locagil.id}", json={"atendimento": False})
    assert r.status_code == 200
    await db.refresh(locagil)
    assert locagil.atendimento_redes is False


async def test_assinatura_so_muda_com_logo_proprio(client, db, admin):
    cena = await _cena(db, admin)
    await _carga(db)
    uranyx = cena["marcas"]["uranyx"]
    antes = (
        await client.get(
            f"/api/marca-emails/{uranyx.id}/assinatura", params={"email": "admin@uranyx.com.br"}
        )
    ).json()
    assert antes["caixa"] == "admin"
    assert "/api/publico/" not in antes["html"]
    await client.put(f"/api/marcas/{uranyx.id}/logo", files=_arquivo(PNG))
    depois = (
        await client.get(
            f"/api/marca-emails/{uranyx.id}/assinatura", params={"email": "admin@uranyx.com.br"}
        )
    ).json()
    assert f"/api/publico/marca/{uranyx.id}/logo?v=" in depois["html"]
    m = await db.get(Marca, uranyx.id, populate_existing=True)
    assert assinatura_email.tem_logo(m)


# ============================================================ o /resumo


async def test_resumo_acrescenta_contas_redes_sites_e_whatsapp(client, db, admin):
    await _cena(db, admin)
    await _carga(db)
    r = await client.get("/api/atendimento/resumo")
    assert r.status_code == 200, r.text
    d = r.json()
    for campo in ("lojas", "canais"):
        assert campo in d  # o de antes continua
    contas = {c["account_name"]: c for c in d["contas"] if c["plataforma"] == "shopee"}
    assert contas["jlas2"]["arquivada"] is True  # a arquivada aparece
    assert d["nao_lidas_arquivadas"] == 0
    assert len(d["whatsapp"]) == 9
    assert {z["final"] for z in d["whatsapp"]} == set(CELULAR)
    assert all(z["ligado"] is False for z in d["whatsapp"])  # nenhum número com canal aqui
    emails = [s["email"] for s in d["sites"]]
    assert "assessoriaempresa@gmail.com" not in emails and "gabrieli@gmail.com" not in emails
    assert set(emails) == {
        "admin@uranyx.com.br",
        "sac@uranyx.com.br",
        "sac@charlots.com.br",
        "sac@poofy.com.br",
    }
    assert {s["email"]: s["ligado"] for s in d["sites"]}["sac@poofy.com.br"] is False
    assert {s["email"]: s["ligado"] for s in d["sites"]}["sac@charlots.com.br"] is True
    redes = {(x["marca"], x["rede"]) for x in d["redes"]}
    assert redes == {("charlots", "facebook"), ("charlots", "instagram")}  # locagil sem a flag


async def _equipe_das_contas(client) -> dict[tuple[str, str], tuple[int | None, str | None]]:
    r = await client.get("/api/atendimento/resumo")
    assert r.status_code == 200, r.text
    return {
        (c["plataforma"], c["account_name"]): (c["sales_team"], c["equipe_nome"])
        for c in r.json()["contas"]
    }


async def test_resumo_manda_o_nome_da_equipe_de_cada_conta(client, db, admin, equipe_4):
    """M-926: o Nome é o do cadastro e a conta sem equipe vai sem nome. O código e a ordem das
    contas continuam os de antes. (Código fora do cadastro o banco não aceita mais: M-921.)"""
    contas = (await _cena(db, admin))["contas"]
    contas["atv"].sales_team = 101
    contas["minas"].sales_team = equipe_4
    contas["poofy"].sales_team = None
    await db.commit()
    antes = await _equipe_das_contas(client)
    assert antes == {
        ("amazon", "poofy"): (None, None),
        ("ml", "atv"): (101, "Equipe 1"),
        ("shopee", "counhago"): (None, None),
        ("shopee", "jlas2"): (None, None),
        ("shopee", "poofy"): (None, None),
        ("tiktok", "minas"): (104, "Equipe 4"),
    }
    assert list(antes) == sorted(antes)
    # Renomeou no cadastro: o próximo /resumo já vem com o nome novo.
    await db.execute(text("UPDATE equipes SET nome = 'Norte' WHERE id = 101"))
    await db.commit()
    assert (await _equipe_das_contas(client))[("ml", "atv")] == (101, "Norte")


async def test_resumo_com_o_cadastro_de_equipes_fora_fica_com_as_contas(
    client, db, admin, monkeypatch
):
    """A leitura das equipes nunca derruba o bloco Contas: sem ela, valem os últimos nomes."""
    from app.services import equipes as equipes_svc

    contas = (await _cena(db, admin))["contas"]
    contas["atv"].sales_team = 102
    await db.commit()

    async def _quebra(session):
        await session.execute(text("select * from tabela_que_nao_existe_1512"))

    monkeypatch.setattr(equipes_svc, "_ler", _quebra)
    vistas = await _equipe_das_contas(client)
    assert len(vistas) == 6 and vistas[("ml", "atv")] == (102, "Equipe 2")


async def test_resumo_nao_cai_se_o_pedaco_novo_falhar(client, db, admin, monkeypatch):
    await _cena(db, admin)

    async def _quebra(*a, **k):
        raise RuntimeError("de propósito")

    monkeypatch.setattr(resumo_origens, "acrescentar", _quebra)
    r = await client.get("/api/atendimento/resumo")
    assert r.status_code == 200
    d = r.json()
    assert d["contas"] == [] and d["whatsapp"] == [] and d["sites"] == [] and d["redes"] == []


def test_ligar_lojas_por_nome_da_integracao():
    from types import SimpleNamespace as N
    from uuid import uuid4

    atlas = N(
        id=uuid4(), platform="shopee", account_name="jlas", integration_id=None, archived_at=None
    )
    mega = N(
        id=uuid4(),
        platform="mercadolivre",
        account_name="mega",
        integration_id=None,
        archived_at=None,
    )
    lojas = [
        N(
            externo_ref=None,
            rede_social_id=None,
            integration_id=None,
            plataforma="shopee",
            conta="Shopee Atlas",
            integracao="jlas",
            store_info_id="x",
        ),
        N(
            externo_ref=None,
            rede_social_id=None,
            integration_id=None,
            plataforma="ml",
            conta="Mega",
            integracao=None,
            store_info_id="x",
        ),
        N(
            externo_ref=None,
            rede_social_id=None,
            integration_id=None,
            plataforma="shopee",
            conta="ninguém",
            integracao=None,
            store_info_id="x",
        ),
        N(
            externo_ref="site:charlots",
            rede_social_id=None,
            integration_id=None,
            plataforma="site",
            conta="x",
            integracao=None,
            store_info_id=None,
        ),
    ]
    resumo_origens.ligar_lojas(lojas, [atlas, mega])
    assert [lj.store_info_id for lj in lojas] == [atlas.id, mega.id, None, None]


@pytest.mark.lojas_por_pessoa
async def test_resumo_de_quem_nao_e_admin_segue_o_escopo(client, db, admin, make_user, auth_as):
    """As réguas da barra (escopo.py): redes só com a permissão delas; site só com a permissão dos Sites e só nas
    caixas SAC/Laudo (a Admin nunca); o WhatsApp só nos canais que a pessoa vê; contas só as dela."""
    await _cena(db, admin)
    await _carga(db)
    vendedor = await make_user(permissions=CAIXA)
    auth_as(vendedor)
    d = (await client.get("/api/atendimento/resumo")).json()
    assert d["redes"] == [] and d["sites"] == [] and d["whatsapp"] == [] and d["contas"] == []
    sites = await make_user(
        permissions={
            "atendimento": {"view": True},
            "atendimento_caixa": {"view": True},
            "atendimento_sites": {"view": True},
        }
    )
    auth_as(sites)
    d = (await client.get("/api/atendimento/resumo")).json()
    assert d["redes"] == []
    assert {s["email"] for s in d["sites"]} == {
        "sac@uranyx.com.br",
        "sac@charlots.com.br",
        "sac@poofy.com.br",
    }  # a caixa Admin (admin@uranyx.com.br) nunca
    # M-962: com Redes sociais no grupo, as redes aparecem (e só elas).
    auth_as(admin)
    todas = (await client.get("/api/atendimento/resumo")).json()["redes"]
    assert todas
    auth_as(await make_user(permissions={"atendimento": {"view": True}, **VE_REDES}))
    d = (await client.get("/api/atendimento/resumo")).json()
    assert [(r["marca"], r["rede"]) for r in d["redes"]] == [(r["marca"], r["rede"]) for r in todas]
    assert d["sites"] == [] and d["whatsapp"] == [] and d["contas"] == []


async def test_trocar_a_caixa_por_endereco_novo_entra_na_lista(client, db, admin):
    cena = await _cena(db, admin)
    await _carga(db)
    charlots = cena["marcas"]["charlots"]  # a que tem conta em Redes Sociais
    r = await client.put(f"/api/marca-emails/{charlots.id}", json={"sac": "novo@charlots.com.br"})
    assert r.status_code == 200, r.text
    m = await db.get(Marca, charlots.id, populate_existing=True)
    assert m.emails == ["novo@charlots.com.br", "sac@charlots.com.br", "sac@poofy.com.br"]


async def test_downgrade_so_desfaz_o_que_a_carga_gravou(db, admin):
    """O downgrade da 0639 roda no schema de teste: o e-mail certo volta ao errado só onde a cópia
    era o errado; o que a tela trocou depois fica."""
    import importlib.util
    from pathlib import Path

    cena = await _cena(db, admin)
    await _carga(db)
    # depois de publicar, alguém troca a caixa SAC da uranyx pela tela
    await db.execute(
        text(
            "UPDATE marca_emails SET email = 'novo@uranyx.com.br' WHERE email = 'sac@uranyx.com.br'"
        )
    )
    await db.commit()
    arq = (
        Path(__file__).resolve().parent.parent / "alembic/versions/0639_atendimento_dados_novos.py"
    )
    spec = importlib.util.spec_from_file_location("m0639", arq)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sqls: list[str] = []
    mod.op = type("Op", (), {"execute": staticmethod(sqls.append)})()
    mod.SCHEMA = TEST_SCHEMA
    # só os UPDATE do começo (os DROP mexeriam nas tabelas dos outros testes)
    try:
        mod.downgrade()
    except AttributeError:
        pass  # o op de mentira não tem drop_index: para nos UPDATE
    for sql in sqls:
        await db.execute(text(sql))
    await db.commit()
    caixas = {
        (e.marca_id, e.tipo): e.email
        for e in (
            await db.scalars(select(MarcaEmail).execution_options(populate_existing=True))
        ).all()
    }
    assert caixas[(cena["marcas"]["charlots"].id, "sac")] == "sac@charlotscom.br"
    assert caixas[(cena["marcas"]["uranyx"].id, "sac")] == "novo@uranyx.com.br"
    barra = (
        await db.execute(
            text("SELECT count(*) FROM atendimento_zap_numeros WHERE nome_na_barra IS NOT NULL")
        )
    ).scalar()
    assert barra == 0


async def test_0639_cria_a_tabela_igual_ao_model(db):
    """A tabela dos telefones da 0639 num schema de rascunho = a do model (colunas, constraints,
    índices); e as colunas novas de marcas e do cadastro das redes batem com o model."""
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    arq = (
        Path(__file__).resolve().parent.parent / "alembic/versions/0639_atendimento_dados_novos.py"
    )
    spec = importlib.util.spec_from_file_location("m0639b", arq)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.down_revision  # uma cabeça só: conferido na publicação
    rascunho = f"{TEST_SCHEMA}_m0639"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.commit()

    def _rodar(conn) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            mod.criar_tabela_linhas(rascunho)

    async def catalogo(schema: str) -> dict:
        colunas = (
            await db.execute(
                text(
                    "SELECT column_name, udt_name, is_nullable, column_default, "
                    "character_maximum_length FROM information_schema.columns "
                    "WHERE table_schema = :s AND table_name = 'atendimento_zap_linhas' "
                    "ORDER BY column_name"
                ),
                {"s": schema},
            )
        ).all()
        cons = (
            await db.execute(
                text(
                    "SELECT co.conname, co.contype::text, pg_get_constraintdef(co.oid) "
                    "FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid "
                    "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                    "WHERE n.nspname = :s AND cl.relname = 'atendimento_zap_linhas' "
                    "ORDER BY co.conname"
                ),
                {"s": schema},
            )
        ).all()
        ind = (
            await db.execute(
                text(
                    "SELECT indexname, replace(indexdef, :p, '') FROM pg_indexes "
                    "WHERE schemaname = :s AND tablename = 'atendimento_zap_linhas' "
                    "ORDER BY indexname"
                ),
                {"s": schema, "p": f"{schema}."},
            )
        ).all()
        sem_default_py = [(c[0], c[1], c[2], c[4]) for c in colunas]  # o default do id é do Python
        return {
            "colunas": sem_default_py,
            "cons": [tuple(c) for c in cons],
            "ind": [tuple(i) for i in ind],
        }

    try:
        conn = await db.connection()
        await conn.run_sync(_rodar)
        await db.commit()
        da_migration = await catalogo(rascunho)
        assert da_migration["colunas"], "a migration não criou a tabela"
        assert da_migration == await catalogo(TEST_SCHEMA)
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


async def test_nome_novo_vai_na_hora_para_a_barra(client, db, admin, zap_aberto):
    from app.models import AtendimentoCanal
    from app.services.atendimento import canais_externos

    db.add(Cadastro(tipo=CadastroTipo.FONE, codigo="11930005555"))
    db.add(
        StoreInfo(user_id=admin.id, platform="shopee", account_name="teste5", phone="11930005555")
    )
    await db.commit()
    _, _, numero = await cadastrar(
        db, pnid="930000000005555", display="+55 11 93000-5555", nome_na_barra=None
    )
    assert numero.canal_id is not None
    linhas = {x["final"]: x for x in (await client.get(f"{ZAP}/numeros")).json()["linhas"]}
    r = await client.patch(f"{ZAP}/numeros/{linhas['5555']['id']}/nome", json={"nome": "teste5"})
    assert r.status_code == 200, r.text
    canal = await db.get(AtendimentoCanal, numero.canal_id, populate_existing=True)
    assert canais_externos.dados_externo(canal).get("nome") == "teste5"
