"""M-783 (Prévia 144, 11/12/2026) — Cadastros › Contas › Plataforma: a coluna Símbolo.

Cobre (routers/plataformas.py):
- PUT /api/plataformas/{codigo}/simbolo (só administrador): PNG, JPG ou SVG até 200 KB; o tipo vem
  dos primeiros bytes, não do que o navegador diz; SVG com script, evento, javascript:, link de fora
  ou objeto embutido é recusado; maior que 200 KB é recusado; nada é gravado na recusa;
- depois de trocar, GET /api/plataformas traz o endereço (com ?v= que muda a cada troca) e o GET do
  endereço devolve a imagem com nosniff e a Content-Security-Policy com sandbox;
- DELETE /api/plataformas/{codigo}/simbolo (só administrador) tira e o endereço volta a "";
- quem não é administrador não troca nem tira, mas vê a imagem; sem login, nada;
- trocar o símbolo não muda código, nome nem ordem.
"""

# ruff: noqa: E501
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models import Plataforma, UserRole
from app.routers.plataformas import SIMBOLO_MAX_BYTES, tipo_do_simbolo
from app.services import plataformas as svc

pytestmark = pytest.mark.asyncio

ROTA = "/api/plataformas"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
SVG = b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#E00"/></svg>'


@pytest.fixture(autouse=True)
def _sem_leitura_guardada(monkeypatch):
    monkeypatch.setattr(svc, "_ultima", None)


@pytest.fixture
async def cadastro(db):
    for ordem, (codigo, nome) in enumerate(
        [("ml", "ML"), ("shopee", "Shopee"), ("shein", "Shein")], 1
    ):
        db.add(Plataforma(codigo=codigo, nome=nome, ordem=ordem))
    await db.commit()


@pytest.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


def _arquivo(conteudo: bytes, nome: str = "s.png", tipo: str = "image/png"):
    return {"file": (nome, conteudo, tipo)}


def _simbolo(r, codigo):
    return next(p["simbolo"] for p in r.json() if p["codigo"] == codigo)


async def test_tipo_pelos_primeiros_bytes():
    assert tipo_do_simbolo(PNG) == "image/png"
    assert tipo_do_simbolo(JPG) == "image/jpeg"
    assert tipo_do_simbolo(SVG) == "image/svg+xml"
    assert (
        tipo_do_simbolo(b"\xef\xbb\xbf<!-- x --><!DOCTYPE svg><svg viewBox='0 0 1 1'></svg>")
        == "image/svg+xml"
    )
    # Não é imagem, ou é um tipo que não entra.
    assert tipo_do_simbolo(b"GIF89a....") is None
    assert tipo_do_simbolo(b"<html><svg></svg></html>") is None
    assert tipo_do_simbolo(b"texto qualquer") is None
    # SVG com coisa que roda ou busca fora.
    for ruim in (
        b"<svg><script>alert(1)</script></svg>",
        b"<svg onload='alert(1)'></svg>",
        b"<svg><a href='javascript:alert(1)'><circle/></a></svg>",
        b"<svg><image href='https://exemplo.com/x.png'/></svg>",
        b"<svg><image xlink:href='//exemplo.com/x.png'/></svg>",
        b"<svg><foreignObject><div/></foreignObject></svg>",
        b"<?xml version='1.0'?><!DOCTYPE svg [<!ENTITY x SYSTEM 'file:///etc/passwd'>]><svg>&x;</svg>",
        b"<svg><style>@import url(https://exemplo.com/a.css);</style></svg>",
        b"<svg><iframe src='x'/></svg>",
    ):
        assert tipo_do_simbolo(ruim) is None, ruim


NS = b'xmlns="http://www.w3.org/2000/svg"'
# A revisão da M-783 (12/12) furou o primeiro filtro com estes; todos têm de ser recusados. (Mesmo os que
# passassem não rodariam: o GET sai com Content-Security-Policy sandbox — ver o teste do endereço.)
FUROS = {
    "svg:script (prefixo)": b"<svg "
    + NS
    + b' xmlns:s="http://www.w3.org/2000/svg"><s:script>alert(1)</s:script></svg>',
    "html:script (XHTML)": b"<svg "
    + NS
    + b' xmlns:h="http://www.w3.org/1999/xhtml"><h:script>alert(1)</h:script></svg>',
    "h:iframe": b"<svg "
    + NS
    + b' xmlns:h="http://www.w3.org/1999/xhtml"><h:iframe src="/"/></svg>',
    "x:foreignObject": b"<svg "
    + NS
    + b' xmlns:x="http://www.w3.org/2000/svg"><x:foreignObject/></svg>',
    "href=&#106;avascript:": b"<svg "
    + NS
    + b'><a href="&#106;avascript:alert(1)"><rect width="9" height="9"/></a></svg>',
    "java&#9;script:": b"<svg "
    + NS
    + b'><a href="java&#9;script:alert(1)"><rect width="9" height="9"/></a></svg>',
    "set href": b"<svg "
    + NS
    + b'><a><set attributeName="href" to="&#x6a;avascript:alert(1)"/><rect/></a></svg>',
    "set href sem entidade": b"<svg "
    + NS
    + b'><a><set attributeName="xlink:href" to="x"/><rect/></a></svg>',
    "animate href": b"<svg "
    + NS
    + b'><a><animate attributeName="href" values="&#x6a;avascript:alert(1)"/><rect/></a></svg>',
    "image href=&#104;ttps": b"<svg "
    + NS
    + b'><image href="&#104;ttps://exemplo.com/x.png" width="9" height="9"/></svg>',
    "xlink:href com entidade": b"<svg "
    + NS
    + b' xmlns:xlink="http://www.w3.org/1999/xlink"><image xlink:href="&#x68;ttp://exemplo.com/x"/></svg>',
    "image href relativo": b"<svg " + NS + b'><image href="/api/x.png"/></svg>',
    "css url() com escape": b"<svg "
    + NS
    + b'><style>rect{fill:url("\\68ttps://exemplo.com/a")}</style><rect/></svg>',
    "@\\69mport": b"<svg "
    + NS
    + b'><style>@\\69mport "\\68ttps://exemplo.com/a.css";</style></svg>',
    "data:text com entidade": b"<svg " + NS + b'><a href="&#100;ata:text/html,x"><rect/></a></svg>',
    "data:application/xhtml+xml": b"<svg "
    + NS
    + b'><a href="data:application/xhtml+xml,x"><rect/></a></svg>',
    "data:image/svg+xml": b"<svg " + NS + b'><image href="data:image/svg+xml;base64,AAAA"/></svg>',
    "ISO-2022-JP script": b'<?xml version="1.0" encoding="ISO-2022-JP"?><svg '
    + NS
    + b"><sc\x1b(Bript>alert(1)</sc\x1b(Bript></svg>",
    "ISO-2022-JP onload": b'<?xml version="1.0" encoding="ISO-2022-JP"?><svg '
    + NS
    + b' o\x1b(Bnload="alert(1)"></svg>',
    "latin1 declarado": b'<?xml version="1.0" encoding="ISO-8859-1"?><svg ' + NS + b"/>",
    "bytes fora do UTF-8": b"<svg " + NS + b"><text>\xe9</text></svg>",
    "xml-stylesheet": b'<?xml-stylesheet type="text/xsl" href="/api/plataformas/b/simbolo"?><svg '
    + NS
    + b"/>",
    "ATTLIST onload": b'<!DOCTYPE svg [<!ATTLIST svg onload CDATA "alert(1)">]><svg ' + NS + b"/>",
    "evento com prefixo": b"<svg "
    + NS
    + b' xmlns:e="http://www.w3.org/2001/xml-events"><rect e:onclick="x()"/></svg>',
    "vbscript:": b"<svg " + NS + b'><a href="vbscript:x"><rect/></a></svg>',
}
# Logos comuns (Figma, Illustrator, Inkscape) passam.
COMUNS = {
    "Figma com <use>": b"<svg "
    + NS
    + b' xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 9 9"><defs><path id="a" d="M0 0h9v9z"/>'
    b'<linearGradient id="g"><stop offset="0" stop-color="#E00"/></linearGradient></defs><use xlink:href="#a" fill="url(#g)"/><use href="#a"/></svg>',
    "Illustrator": b'<?xml version="1.0" encoding="utf-8"?>\n<!-- Generator: Adobe Illustrator 27.0.0 -->\n<svg version="1.1" id="Layer_1" '
    + NS
    + b' xmlns:xlink="http://www.w3.org/1999/xlink" x="0px" y="0px" viewBox="0 0 24 24" xml:space="preserve">'
    b'<style type="text/css">.st0{fill:#FF6A00;}</style><path class="st0" d="M0 0h9v9z"/></svg>',
    "Inkscape": b'<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n<svg '
    + NS
    + b' xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd"'
    b' xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" sodipodi:docname="logo.svg"><sodipodi:namedview id="n" inkscape:zoom="1"/>'
    b'<g inkscape:label="Camada 1" style="fill:url(#g)"><circle cx="5" cy="5" r="4"/></g>'
    + "<text>Ação</text></svg>".encode(),
    "imagem raster embutida": b"<svg "
    + NS
    + b'><image href="data:image/png;base64,iVBORw0KGgo=" width="9" height="9"/></svg>',
}


@pytest.mark.parametrize("nome", sorted(FUROS))
async def test_svg_furos_recusados(nome):
    assert tipo_do_simbolo(FUROS[nome]) is None, nome


@pytest.mark.parametrize("nome", sorted(COMUNS))
async def test_svg_de_logo_comum_passa(nome):
    assert tipo_do_simbolo(COMUNS[nome]) == "image/svg+xml", nome


async def test_trocar_png_aparece_na_lista_e_no_endereco(client, cadastro, admin):
    r = await client.put(
        f"{ROTA}/shein/simbolo", files=_arquivo(PNG, tipo="application/octet-stream")
    )
    assert r.status_code == 200, r.text
    end = r.json()["simbolo"]
    assert end.startswith("/api/plataformas/shein/simbolo?v=")
    assert (r.json()["codigo"], r.json()["nome"], r.json()["ordem"]) == ("shein", "Shein", 3)
    assert _simbolo(await client.get(ROTA), "shein") == end
    assert _simbolo(await client.get(ROTA), "ml") == ""
    img = await client.get(end)
    assert img.status_code == 200
    assert img.content == PNG
    assert img.headers["content-type"] == "image/png"
    assert img.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in img.headers["content-security-policy"]
    assert "default-src 'none'" in img.headers["content-security-policy"]


async def test_svg_e_jpg_entram_e_o_endereco_muda_a_cada_troca(client, cadastro, admin, db):
    r1 = await client.put(f"{ROTA}/ml/simbolo", files=_arquivo(SVG, "s.svg", "image/svg+xml"))
    assert r1.status_code == 200, r1.text
    assert (await client.get(r1.json()["simbolo"])).headers["content-type"] == "image/svg+xml"
    # Outra troca (5 ms depois): o endereço muda (milissegundos), e o navegador não fica com a velha.
    p = (await db.execute(select(Plataforma).where(Plataforma.codigo == "ml"))).scalar_one()
    p.simbolo_em = p.simbolo_em - timedelta(milliseconds=5)
    await db.commit()
    antes = _simbolo(await client.get(ROTA), "ml")
    r2 = await client.put(f"{ROTA}/ml/simbolo", files=_arquivo(JPG, "s.jpg", "image/jpeg"))
    assert r2.status_code == 200
    assert r2.json()["simbolo"] != antes
    img = await client.get(r2.json()["simbolo"])
    assert img.headers["content-type"] == "image/jpeg"
    assert img.content == JPG


async def test_recusas_nao_gravam_nada(client, cadastro, admin):
    grande = b"\x89PNG\r\n\x1a\n" + b"\x00" * SIMBOLO_MAX_BYTES
    r = await client.put(f"{ROTA}/shopee/simbolo", files=_arquivo(grande))
    assert r.status_code == 413
    assert r.json()["detail"]["code"] == "simbolo_grande"
    r = await client.put(
        f"{ROTA}/shopee/simbolo", files=_arquivo(b"GIF89a....", "a.gif", "image/gif")
    )
    assert r.status_code == 415
    assert r.json()["detail"]["code"] == "simbolo_tipo"
    r = await client.put(
        f"{ROTA}/shopee/simbolo",
        files=_arquivo(b"<svg onload='x()'></svg>", "a.svg", "image/svg+xml"),
    )
    assert r.status_code == 415
    assert r.json()["detail"]["code"] == "simbolo_svg", "SVG recusado diz que é o SVG, não o tipo"
    assert "Exporte de novo" in r.json()["detail"]["mensagem"]
    r = await client.put(f"{ROTA}/shopee/simbolo", files=_arquivo(b"", "vazio.png"))
    assert r.status_code == 415
    assert _simbolo(await client.get(ROTA), "shopee") == ""
    assert (await client.get(f"{ROTA}/shopee/simbolo")).status_code == 404
    # Exatamente 200 KB entra.
    no_limite = b"\x89PNG\r\n\x1a\n" + b"\x00" * (SIMBOLO_MAX_BYTES - 8)
    assert (
        await client.put(f"{ROTA}/shopee/simbolo", files=_arquivo(no_limite))
    ).status_code == 200
    # Plataforma que não existe.
    assert (await client.put(f"{ROTA}/naoexiste/simbolo", files=_arquivo(PNG))).status_code == 404


async def test_tirar_volta_ao_desenho(client, cadastro, admin):
    await client.put(f"{ROTA}/shein/simbolo", files=_arquivo(PNG))
    r = await client.delete(f"{ROTA}/shein/simbolo")
    assert r.status_code == 200
    assert r.json()["simbolo"] == ""
    assert _simbolo(await client.get(ROTA), "shein") == ""
    assert (await client.get(f"{ROTA}/shein/simbolo")).status_code == 404
    # Tirar de quem não tem não quebra.
    assert (await client.delete(f"{ROTA}/ml/simbolo")).status_code == 200


async def test_so_administrador_troca_ou_tira_todos_veem(client, cadastro, make_user, auth_as):
    adm = await make_user(role=UserRole.ADMIN)
    auth_as(adm)
    end = (await client.put(f"{ROTA}/shein/simbolo", files=_arquivo(PNG))).json()["simbolo"]
    auth_as(await make_user(permissions={"lojas_info": {"view": True, "edit": True}}))
    assert (await client.put(f"{ROTA}/ml/simbolo", files=_arquivo(PNG))).status_code == 403
    assert (await client.delete(f"{ROTA}/shein/simbolo")).status_code == 403
    assert (await client.get(end)).status_code == 200
    assert _simbolo(await client.get(ROTA), "ml") == ""
    assert _simbolo(await client.get(ROTA), "shein") == end
    auth_as(None)
    assert (await client.get(end)).status_code == 401
