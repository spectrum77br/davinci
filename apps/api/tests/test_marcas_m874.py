# ruff: noqa: E501  (frases dos casos)
"""M-874 (Harry 14/12/2026): o campo "Domínio" só um e a lixeira também na caixa SAC e Admin.

O que se garante (dados de mentira, uma marca de teste):
- PATCH /api/marcas com a lista de e-mails SEM a caixa: apaga a linha SAC/Admin de marca_emails e
  esvazia o sac_email, na mesma gravação; a outra caixa, a outra marca, o login e os domínios não
  mudam; sem `emails` no corpo, nada sai; o pedido recusado não tira nada;
- fica no Histórico; só quem edita marca (403 para quem só vê);
- a lista diz o que cada e-mail é (`envio`, `redes`): a tela avisa o que sai junto;
- `dominios` no Nova marca e no Editar; as colunas antigas não mudam;
- a leitura dos e-mails usa a lista `dominios` (vazia, as colunas antigas), sem trocar a ordem dos
  domínios de hoje;
- o número do site na Caixa não some quando a caixa SAC sai;
- a trava do Domínio: cada parte é limpa como a leitura dos e-mails a limpa (sem https://, www.,
  caminho) e gravada já limpa; ".com.br", "com.br", sem ponto, ".." ou letra estranha = 422
  "Domínio inválido: X" (senão a marca viraria dona de todos os .com.br).
"""

from __future__ import annotations

from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text

from app.config import get_settings
from app.models import Marca, MarcaEmail, UserRole
from app.schemas.atendimento import SiteAtendimentoOut
from app.schemas.marcas import MarcaPatch
from app.security.jwt import issue_session_token
from app.services.atendimento.resumo_origens import _numero_dos_sites
from app.services.mail_atendimento.rotear import _dominios_da_marca

PODE = {"marcas": {"view": True, "edit": True, "delete": True}}
SO_VE = {"marcas": {"view": True, "edit": False, "delete": False}}


@pytest_asyncio.fixture
async def editor(make_user, auth_as):
    u = await make_user(permissions=PODE, role=UserRole.USER)
    auth_as(u)
    return u


async def _marca(db, nome: str, *, sac_email: str | None = None, **caixas: str) -> Marca:
    m = Marca(
        nome=nome,
        slug=nome,
        email=f"registro@{nome}.example",
        sac_email=sac_email,
        emails=[f"adm@{nome}.com.br"],
        dominios=[f"{nome}.com.br"],
        dominio_br=f"{nome}.com.br",
    )
    db.add(m)
    await db.flush()
    db.add_all([MarcaEmail(marca_id=m.id, tipo=t, email=e) for t, e in caixas.items()])
    await db.commit()
    return m


async def _caixas(db, marca_id) -> dict[str, str]:
    linhas = await db.execute(
        select(MarcaEmail.tipo, MarcaEmail.email).where(MarcaEmail.marca_id == marca_id)
    )
    return {str(t): str(e) for t, e in linhas.all()}


async def test_tirar_a_caixa_da_lista_apaga_a_caixa(client, db, editor):
    m = await _marca(
        db,
        "teste1",
        sac_email="sac@teste1.com.br",
        sac="sac@teste1.com.br",
        admin="admin@teste1.com.br",
    )
    outra = await _marca(db, "teste2", sac_email="sac@teste1.com.br", sac="sac@teste1.com.br")
    antes = (await client.get(f"/api/marcas/{m.id}")).json()
    assert antes["emails"] == ["adm@teste1.com.br", "admin@teste1.com.br", "sac@teste1.com.br"]
    assert antes["emails_caixa"] == [
        {"email": "adm@teste1.com.br", "caixa": None, "envio": [], "redes": False},
        {"email": "admin@teste1.com.br", "caixa": "admin", "envio": ["admin"], "redes": False},
        {"email": "sac@teste1.com.br", "caixa": "sac", "envio": ["sac"], "redes": True},
    ]

    # sem a SAC: a linha SAC e o sac_email saem; a Admin e o resto ficam
    r = await client.patch(
        f"/api/marcas/{m.id}", json={"emails": ["adm@teste1.com.br", "Admin@teste1.com.br"]}
    )
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["emails"] == ["adm@teste1.com.br", "admin@teste1.com.br"]
    assert b["sac_email"] is None
    assert b["email"] == "registro@teste1.example" and b["dominios"] == ["teste1.com.br"]
    assert await _caixas(db, m.id) == {"admin": "admin@teste1.com.br"}

    # a outra marca, com o MESMO endereço, não muda
    o = (await client.get(f"/api/marcas/{outra.id}")).json()
    assert o["sac_email"] == "sac@teste1.com.br"
    assert await _caixas(db, outra.id) == {"sac": "sac@teste1.com.br"}

    # sem a Admin: sai também; lista vazia = nenhum e-mail
    r = await client.patch(f"/api/marcas/{m.id}", json={"emails": []})
    assert r.status_code == 200 and r.json()["emails"] == []
    assert await _caixas(db, m.id) == {}


async def test_outro_campo_e_null_nao_tiram_caixa(client, db, editor):
    m = await _marca(db, "teste1", sac_email="sac@teste1.com.br", sac="sac@teste1.com.br")
    for corpo in ({"obs": "x"}, {"emails": None}, {"dominios": ["teste1.com.br", "teste1.net"]}):
        r = await client.patch(f"/api/marcas/{m.id}", json=corpo)
        assert r.status_code == 200, r.text
        assert r.json()["sac_email"] == "sac@teste1.com.br"
        assert await _caixas(db, m.id) == {"sac": "sac@teste1.com.br"}


async def test_caixa_antiga_com_sobra_em_volta_fica(client, db, editor):
    """Uma caixa antiga gravada com tab/quebra de linha em volta: estando na lista, não sai."""
    m = await _marca(db, "teste1", admin="\tAdmin@teste1.com.br\n")
    lista = (await client.get(f"/api/marcas/{m.id}")).json()["emails"]
    assert "admin@teste1.com.br" in lista
    r = await client.patch(f"/api/marcas/{m.id}", json={"emails": [*lista, "novo@teste1.com.br"]})
    assert r.status_code == 200, r.text
    assert await _caixas(db, m.id) == {"admin": "\tAdmin@teste1.com.br\n"}


async def test_so_o_sac_das_redes_esvazia_o_campo_e_a_caixa_de_envio_fica(client, db, editor):
    """O caso da charlots de hoje: o SAC das redes é um endereço, a caixa de envio é outro."""
    m = await _marca(db, "teste1", sac_email="sac@redes.com.br", sac="sac@teste1.com.br")
    lista = (await client.get(f"/api/marcas/{m.id}")).json()["emails_caixa"]
    assert {e["email"]: (e["caixa"], e["envio"], e["redes"]) for e in lista} == {
        "adm@teste1.com.br": (None, [], False),
        "sac@redes.com.br": ("sac", [], True),
        "sac@teste1.com.br": ("sac", ["sac"], False),
    }
    r = await client.patch(
        f"/api/marcas/{m.id}", json={"emails": ["adm@teste1.com.br", "sac@teste1.com.br"]}
    )
    assert r.status_code == 200 and r.json()["sac_email"] is None
    assert await _caixas(db, m.id) == {"sac": "sac@teste1.com.br"}


async def test_recusa_nao_tira_a_caixa(client, db, editor):
    m = await _marca(db, "teste1", sac="sac@teste1.com.br")
    mid = m.id
    await _marca(db, "teste2")
    for corpo, codigo in (
        ({"emails": [], "slug": "teste2"}, 409),
        ({"emails": [], "company_id": str(uuid4())}, 404),
        ({"emails": ["sem-arroba"]}, 422),
    ):
        assert (await client.patch(f"/api/marcas/{mid}", json=corpo)).status_code == codigo
        assert await _caixas(db, mid) == {"sac": "sac@teste1.com.br"}


async def test_so_quem_edita_marca(client, db, make_user, auth_as):
    m = await _marca(db, "teste1", sac="sac@teste1.com.br")
    auth_as(await make_user(permissions=SO_VE, role=UserRole.USER))
    r = await client.patch(f"/api/marcas/{m.id}", json={"emails": []})
    assert r.status_code == 403
    assert await _caixas(db, m.id) == {"sac": "sac@teste1.com.br"}


async def test_fica_no_historico(client, db, make_user):
    """Com o login de verdade (o cookie): o gatilho das duas tabelas anota em nome da pessoa."""
    pessoa = await make_user(permissions=PODE, role=UserRole.USER)
    token, _, _ = issue_session_token(sub=pessoa.open_id, role=pessoa.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    m = await _marca(db, "teste1", sac_email="sac@teste1.com.br", sac="sac@teste1.com.br")
    await db.execute(text("DELETE FROM historico_alteracao"))
    await db.commit()
    r = await client.patch(f"/api/marcas/{m.id}", json={"emails": ["adm@teste1.com.br"]})
    assert r.status_code == 200, r.text
    linhas = (
        await db.execute(text("SELECT tabela, operacao, ator_id FROM historico_alteracao"))
    ).all()
    assert {(t, op) for t, op, _a in linhas} == {("marcas", "U"), ("marca_emails", "D")}, linhas
    assert {a for _t, _op, a in linhas} == {pessoa.id}


async def test_dominios_no_nova_marca_e_no_editar(client, db, editor):
    r = await client.post(
        "/api/marcas",
        json={"nome": "Teste 874", "dominios": ["Teste.com.br", "teste.com", "teste.com"]},
    )
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["dominios"] == ["teste.com", "teste.com.br"]
    assert b["dominio_br"] is None and b["dominio"] is None
    # sem o campo e com null: sem domínio
    assert (await client.post("/api/marcas", json={"nome": "T2"})).json()["dominios"] == []
    r = await client.post("/api/marcas", json={"nome": "T3", "dominios": None})
    assert r.status_code == 201 and r.json()["dominios"] == []
    r = await client.post("/api/marcas", json={"nome": "T4", "dominios": ["com espaço"]})
    assert r.status_code == 422
    # incluir e tirar no Editar; a coluna antiga fica como está
    m = await _marca(db, "teste1")
    r = await client.patch(
        f"/api/marcas/{m.id}", json={"dominios": ["teste1.com.br", "teste1.net"]}
    )
    assert r.json()["dominios"] == ["teste1.com.br", "teste1.net"]
    assert r.json()["dominio_br"] == "teste1.com.br"
    r = await client.patch(f"/api/marcas/{m.id}", json={"dominios": ["teste1.net"]})
    assert r.json()["dominios"] == ["teste1.net"] and r.json()["dominio_br"] == "teste1.com.br"


RECUSADOS = [
    (".com.br", ".com.br"),
    ("uranyx .com.br", "uranyx"),  # vira 2 partes; as duas recusadas, a frase diz a 1ª
    ("uranyx. com.br", "uranyx."),
    ("com.br", "com.br"),
    ("net.br", "net.br"),
    ("com", "com"),
    ("semponto", "semponto"),
    ("a..com", "a..com"),
    ("uranyx.com.br.", "uranyx.com.br."),
    ("uranyx_loja.com.br", "uranyx_loja.com.br"),
    ("uranyx.com.br:8080", "uranyx.com.br:8080"),
    ("https://", "https://"),
    ("x" * 250 + ".com.br", "x" * 250 + ".com.br"),
]


@pytest.mark.parametrize(("digitado", "na_frase"), RECUSADOS)
async def test_dominio_invalido_e_recusado(client, db, editor, digitado, na_frase):
    m = await _marca(db, "teste1")
    r = await client.patch(f"/api/marcas/{m.id}", json={"dominios": ["teste1.net", digitado]})
    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["msg"].endswith(f"Domínio inválido: {na_frase}"), r.text
    assert (await client.get(f"/api/marcas/{m.id}")).json()["dominios"] == ["teste1.com.br"]
    r = await client.post("/api/marcas", json={"nome": "Teste 874", "dominios": [digitado]})
    assert r.status_code == 422, r.text


async def test_dominio_limpo_antes_de_gravar(client, db, editor):
    m = await _marca(db, "teste1")
    r = await client.patch(
        f"/api/marcas/{m.id}",
        json={"dominios": ["https://www.Uranyx.net/loja", " HTTP://Uranyx.COM.br/ ", "uranyx.net"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["dominios"] == ["uranyx.com.br", "uranyx.net"]
    # 3 domínios válidos: a lista gravada igual (A–Z)
    tres = ["loja-teste.com.br", "teste1.com", "teste1.com.br"]
    r = await client.patch(f"/api/marcas/{m.id}", json={"dominios": tres})
    assert r.status_code == 200 and r.json()["dominios"] == tres
    # várias partes numa só (ponto e vírgula, vírgula, espaço) também valem
    r = await client.patch(f"/api/marcas/{m.id}", json={"dominios": ["teste1.com; teste1.com.br"]})
    assert r.json()["dominios"] == ["teste1.com", "teste1.com.br"]


# Os domínios das 9 marcas de produção (14/12/2026): todos continuam passando, iguais.
PRODUCAO = [
    ["12paxion.com.br"],
    ["7buyers.com", "7buyers.com.br"],
    ["ccdallas.com.br"],
    ["charlots.com.br"],
    ["charlots.com.br", "charlotspark.com.br"],
    ["doscatos.com", "doscatos.com.br"],
    ["locagil.com", "locagil.com.br"],
    ["lukako.com", "lukako.com.br"],
    ["uranyx.com", "uranyx.com.br"],
]


@pytest.mark.parametrize("lista", PRODUCAO)
def test_os_dominios_de_producao_passam(lista):
    assert MarcaPatch(dominios=lista).dominios == lista


def _m(dominios, br=None, com=None) -> Marca:
    return Marca(nome="x", slug="x", dominios=dominios, dominio_br=br, dominio=com)


def test_a_leitura_usa_a_lista_de_dominios():
    # a lista manda: o que saiu dela não vale mais, o que entrou vale
    assert _dominios_da_marca(_m(["b.net"], "a.com.br", "a.com")) == ("b.net",)
    assert _dominios_da_marca(_m(["a.com", "a.com.br", "a.net"], "a.com.br", "a.com")) == (
        "a.com.br",
        "a.com",
        "a.net",
    )  # os de hoje na ordem de hoje: a mesma lista não muda o hash do índice
    # vazia (ou a marca antiga sem a lista): as colunas antigas, como sempre
    assert _dominios_da_marca(_m([], "a.com.br; www.a.com", "https://A.net/x")) == (
        "a.com.br",
        "a.com",
        "a.net",
    )
    assert _dominios_da_marca(_m(None, "a.com.br")) == ("a.com.br",)
    assert _dominios_da_marca(_m([])) == ()
    # a mesma limpeza dos campos antigos
    assert _dominios_da_marca(_m(["https://www.b.com/loja", "sem-ponto"])) == ("b.com",)


def _site(email: str, ref: str | None) -> SiteAtendimentoOut:
    return SiteAtendimentoOut(
        email=email,
        marca_id=uuid4(),
        marca="x",
        caixa=None,
        ligado=ref is not None,
        externo_ref=ref,
        nao_lidas_duoke=0,
    )


def test_o_numero_do_site_nao_some_sem_a_caixa_sac():
    lidas = {"site:uranyx": 4, "site:charlots": 2}
    com_sac = [
        _site("adm@uranyx.com.br", "site:uranyx"),
        _site("sac@uranyx.com", None),
        _site("sac@uranyx.com.br", "site:uranyx"),
    ]
    _numero_dos_sites(com_sac, lidas)
    assert [s.nao_lidas_duoke for s in com_sac] == [0, 0, 4]  # como hoje
    sem_sac = [
        _site("vendas@uranyx.com.br", "site:uranyx"),
        _site("adm@uranyx.com.br", "site:uranyx"),
        _site("sac@charlots.com.br", "site:charlots"),
    ]
    _numero_dos_sites(sem_sac, lidas)
    assert [s.nao_lidas_duoke for s in sem_sac] == [0, 4, 2]
    # O mesmo site em duas marcas: o número vai numa linha só (a soma da Caixa não dobra).
    duas = [_site("sac@uranyx.com.br", "site:uranyx"), _site("sac@uranyx.com.br", "site:uranyx")]
    _numero_dos_sites(duas, lidas)
    assert sorted(s.nao_lidas_duoke for s in duas) == [0, 4]


@pytest.mark.parametrize("ref", ["site:uranyx"])
def test_site_sem_conversa_fica_zero(ref):
    linhas = [_site("sac@uranyx.com.br", ref)]
    _numero_dos_sites(linhas, {})
    assert linhas[0].nao_lidas_duoke == 0
