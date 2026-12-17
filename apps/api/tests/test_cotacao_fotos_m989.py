"""M-989 (Prévia 157, Parte C; 16/12/2026): as Fotos da Cotação de Compras, guardadas no MEGA.

- Cada linha da Cotação (M-988) tem uma pasta no MEGA, `<raiz do depto>/Cotação/<produto>` (o "/"
  do produto vira "-"), criada no 1º envio e gravada na linha. Os arquivos ficam em
  `cotacao_arquivos`: é dela que sai a lista e o número da coluna Fotos.
- O ✕ manda o arquivo para a LIXEIRA do MEGA (rota nova do sidecar, /lixeira_arquivo); se o MEGA
  falhar, sai da lista do mesmo jeito, com aviso.
- "Usar fator" sobe o PDF da simulação para as Fotos; MEGA fora = o fator fica, com aviso.
- A cerca dos centros de custo (M-982) e as permissões valem para as rotas novas.

O sidecar é o de verdade (infra/megacmd/app.py) com o MEGAcmd de mentira dos testes da Tabela de
Preços: nada vai ao MEGA de verdade. O Banco Central também é de mentira.
"""

from __future__ import annotations

import io
import re
from datetime import date
from decimal import Decimal
from typing import Any

import fitz
import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import func, select, text

from app.models import CotacaoArquivo, CotacaoItem, UserRole
from app.models.base import Base
from app.services import compras_simulador as cs
from app.services import cotacao_fotos
from app.services.mega_fotos import MegaError
from tests.test_centros_custo_usuario_m982 import FORA, _ids, _pessoa, cena  # noqa: F401
from tests.test_cotacao_lista_m988 import (
    ARQUIVO_0681,
    EDITAR,
    TUDO,
    URL,
    VER,
    _carregar,
    _fornecedor,
    _item,
    _rodar,
    matriz_limpa,  # noqa: F401
)
from tests.test_pricing_excluir_produto_mega import MegaComLixeira
from tests.test_pricing_mega_embalagens import SIDECAR

pytestmark = pytest.mark.asyncio

PASTA_AIRFRYER = "/uranyx/Cotação/airfryer vidro UAF001 M1 110-220v"
NOME_PDF = "Simulação · fator 2,03 · US$ 19,30 × 2.270 · 16-12-2026.pdf"


@pytest_asyncio.fixture(autouse=True)
async def bcb(monkeypatch):
    """O Banco Central de mentira: o PTAX de 16/12/2026 (5,7691)."""

    async def falso(dia: date):
        return (Decimal("5.7691"), date(2026, 12, 16))

    monkeypatch.setattr(cs, "baixar_ptax", falso)
    monkeypatch.setattr(cs, "hoje", lambda: date(2026, 12, 16))


class MegaDaCotacao(MegaComLixeira):
    """O MEGA de mentira com a lixeira de UM arquivo (`mega-mv` do arquivo para //bin)."""

    def run(self, cmd: list[str], *, timeout: int = 0, input_text: str | None = None):
        if cmd[0] == "mega-mv" and cmd[1] in self.arquivos:
            self.lixeira.append((cmd[1], cmd[2]))
            del self.arquivos[cmd[1]]
            return 0, ""
        return super().run(cmd, timeout=timeout, input_text=input_text)

    async def request(self, method: str, path: str, **kw: Any) -> dict:
        if path == "/lixeira_arquivo":
            self.chamadas.append((method, path))
            if self.fora_do_ar:
                raise MegaError("sidecar MEGA inacessível: fora do ar", 503)
            try:
                return SIDECAR.lixeira_arquivo(SIDECAR.LixeiraIn(path=kw["json"]["path"]), None)
            except HTTPException as exc:
                raise MegaError(str(exc.detail), exc.status_code) from exc
        return await super().request(method, path, **kw)


@pytest.fixture
def mega(monkeypatch) -> MegaDaCotacao:
    m = MegaDaCotacao()
    monkeypatch.setattr(SIDECAR, "run", m.run)
    monkeypatch.setattr("app.services.cotacao_fotos.sidecar_request", m.request)
    monkeypatch.setattr("app.routers.pricing_mega.sidecar_stream", m.stream)
    monkeypatch.setattr("app.routers.pricing_mega.sidecar_bytes", m.bytes_)
    return m


def _arquivos(*nomes: str, conteudo: bytes = b"\xff\xd8foto") -> list[tuple[str, tuple]]:
    return [("files", (n, io.BytesIO(conteudo), "application/octet-stream")) for n in nomes]


async def _editor(db, make_user, auth_as, perms=EDITAR, nome="harry potter"):
    u = await make_user(permissions=perms)
    u.name = nome
    await db.commit()
    auth_as(u)
    return u


# ─────────────────────────────────────────────── enviar, listar, abrir


async def test_envia_fotos_e_pdf_na_pasta_do_produto(db, client, make_user, auth_as, mega):
    a = await _item(db, valor_usd=Decimal("19.30"))
    outro = await _item(db, produto="sluchie USL001", ordem=1)
    await _editor(db, make_user, auth_as)

    # Antes do 1º envio: a pasta é a padrão (o "/" do produto vira "-"), sem nada dentro.
    r = await client.get(f"{URL}/{a.id}/arquivos")
    assert r.status_code == 200, r.text
    assert r.json() == {"pasta": PASTA_AIRFRYER, "arquivos": [], "pode_editar": True}
    assert mega.chamadas == []  # a lista sai do banco

    r = await client.post(
        f"{URL}/{a.id}/arquivos", files=_arquivos("frente.jpg", "C:\\fakepath\\ficha.PDF")
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["pasta"] == PASTA_AIRFRYER
    # Na ordem do envio e, no mesmo envio, do nome.
    assert [(x["nome"], x["tipo"], x["enviado_por_nome"]) for x in corpo["arquivos"]] == [
        ("ficha.PDF", "pdf", "harry potter"),
        ("frente.jpg", "foto", "harry potter"),
    ]
    assert set(mega.arquivos) == {f"{PASTA_AIRFRYER}/frente.jpg", f"{PASTA_AIRFRYER}/ficha.PDF"}

    # O mesmo nome de novo (e repetido no envio): ganha " (2)", " (3)" — sem maiúscula.
    r = await client.post(f"{URL}/{a.id}/arquivos", files=_arquivos("FRENTE.jpg", "frente.jpg"))
    assert r.status_code == 200, r.text
    assert {f"{PASTA_AIRFRYER}/FRENTE (2).jpg", f"{PASTA_AIRFRYER}/frente (3).jpg"} <= set(
        mega.arquivos
    )
    assert len(r.json()["arquivos"]) == 4

    # O número da coluna Fotos; a pasta fica na linha (renomear o produto não espalha as fotos).
    r = await client.get(URL, params={"categoria": "eletro"})
    assert {x["produto"]: x["arquivos"] for x in r.json()} == {
        "airfryer vidro UAF001 M1 110/220v": 4,
        "sluchie USL001": 0,
    }
    assert (await client.patch(f"{URL}/{a.id}", json={"produto": "airfryer 2"})).status_code == 200
    assert (await client.get(f"{URL}/{a.id}/arquivos")).json()["pasta"] == PASTA_AIRFRYER
    row = await db.get(CotacaoItem, a.id, populate_existing=True)
    assert row.pasta_mega == PASTA_AIRFRYER
    assert (await client.get(f"{URL}/{outro.id}/arquivos")).json()["arquivos"] == []


async def test_abre_a_miniatura_e_baixa(db, client, make_user, auth_as, mega):
    a = await _item(db)
    b = await _item(db, produto="outro", ordem=1)
    await _editor(db, make_user, auth_as)
    r = await client.post(f"{URL}/{a.id}/arquivos", files=_arquivos("frente.jpg", "ficha.pdf"))
    ids = {x["nome"]: x["id"] for x in r.json()["arquivos"]}

    r = await client.get(f"{URL}/{a.id}/arquivos/{ids['frente.jpg']}", params={"miniatura": 1})
    assert (r.status_code, r.headers["content-type"], r.content) == (
        200,
        "image/jpeg",
        b"MINI:\xff\xd8foto",
    )
    assert mega.lados == [320]
    r = await client.get(
        f"{URL}/{a.id}/arquivos/{ids['frente.jpg']}", params={"miniatura": 1, "grande": 1}
    )
    assert mega.lados == [320, 1600]
    r = await client.get(f"{URL}/{a.id}/arquivos/{ids['frente.jpg']}", params={"baixar": 1})
    assert r.status_code == 200 and r.content == b"\xff\xd8foto"
    assert r.headers["content-disposition"].startswith("attachment")
    # O PDF inteiro sai como download.
    r = await client.get(f"{URL}/{a.id}/arquivos/{ids['ficha.pdf']}")
    assert r.status_code == 200 and r.headers["content-disposition"].startswith("attachment")

    # O arquivo de outra linha não sai por esta.
    r = await client.get(f"{URL}/{b.id}/arquivos/{ids['frente.jpg']}")
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "arquivo_nao_encontrado")
    r = await client.delete(f"{URL}/{b.id}/arquivos/{ids['frente.jpg']}")
    assert r.status_code == 404
    assert len(mega.arquivos) == 2


async def test_recusa_tipo_quantidade_e_mega_fora(db, client, make_user, auth_as, mega):
    a = await _item(db)
    await _editor(db, make_user, auth_as)
    r = await client.post(
        f"{URL}/{a.id}/arquivos", files=_arquivos("frente.jpg", "video.mp4", "planilha.xlsx")
    )
    assert r.status_code == 400
    assert r.json()["detail"] == {
        "code": "tipo_nao_aceito",
        "arquivos": ["video.mp4", "planilha.xlsx"],
    }
    nomes = [f"f{i}.jpg" for i in range(cotacao_fotos.ARQUIVOS_POR_ENVIO + 1)]
    r = await client.post(f"{URL}/{a.id}/arquivos", files=_arquivos(*nomes))
    assert (r.status_code, r.json()["detail"]["code"]) == (400, "too_many_files")
    assert mega.chamadas == []

    mega.fora_do_ar = True
    r = await client.post(f"{URL}/{a.id}/arquivos", files=_arquivos("frente.jpg"))
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "mega_sidecar")
    assert await db.scalar(select(func.count()).select_from(CotacaoArquivo)) == 0
    assert (await db.get(CotacaoItem, a.id, populate_existing=True)).pasta_mega is None


# ─────────────────────────────────────────────── o ✕ (lixeira do MEGA)


async def test_x_manda_para_a_lixeira_do_mega(db, client, make_user, auth_as, mega):
    a = await _item(db)
    await _editor(db, make_user, auth_as)
    r = await client.post(f"{URL}/{a.id}/arquivos", files=_arquivos("frente.jpg", "lado.jpg"))
    ids = {x["nome"]: x["id"] for x in r.json()["arquivos"]}

    r = await client.delete(f"{URL}/{a.id}/arquivos/{ids['frente.jpg']}")
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "mega": True, "aviso": None}
    ((origem, destino),) = mega.lixeira
    assert origem == f"{PASTA_AIRFRYER}/frente.jpg"
    assert re.fullmatch(
        r"//bin/frente \(excluído no DaVinci \d\d-\d\d-\d{4} \d\dh\d\dm\d\ds UTC"
        r" [0-9a-f]{6}\)\.jpg",
        destino,
    )
    assert set(mega.arquivos) == {f"{PASTA_AIRFRYER}/lado.jpg"}
    r = await client.get(f"{URL}/{a.id}/arquivos")
    assert [x["nome"] for x in r.json()["arquivos"]] == ["lado.jpg"]

    # MEGA fora: sai da lista do mesmo jeito, com o aviso (o arquivo fica no MEGA).
    mega.fora_do_ar = True
    r = await client.delete(f"{URL}/{a.id}/arquivos/{ids['lado.jpg']}")
    assert r.status_code == 200
    corpo = r.json()
    assert (corpo["ok"], corpo["mega"]) == (True, False)
    assert corpo["aviso"].startswith(
        f"Tirado da lista, mas o arquivo ficou no MEGA ({PASTA_AIRFRYER}/"
    )
    assert (await client.get(URL, params={"categoria": "eletro"})).json()[0]["arquivos"] == 0
    # Excluir a linha (a caixinha Excluir) não mexe no MEGA.
    mega.fora_do_ar = False
    mega.chamadas.clear()
    await _editor(db, make_user, auth_as, perms=TUDO, nome="quem exclui")
    assert (await client.delete(f"{URL}/{a.id}")).status_code == 204
    assert mega.chamadas == []


async def test_sidecar_lixeira_arquivo_so_aceita_um_arquivo(monkeypatch):
    m = MegaDaCotacao()
    monkeypatch.setattr(SIDECAR, "run", m.run)
    m.arquivo(f"{PASTA_AIRFRYER}/frente.jpg", f"{PASTA_AIRFRYER}/sub/x.jpg")

    def tirar(caminho: str) -> int:
        try:
            SIDECAR.lixeira_arquivo(SIDECAR.LixeiraIn(path=caminho), None)
        except HTTPException as exc:
            return exc.status_code
        return 200

    assert tirar(f"{PASTA_AIRFRYER}/sub") == 404  # pasta, não arquivo
    assert tirar(f"{PASTA_AIRFRYER}/nao existe.jpg") == 404
    assert tirar("/uranyx/frente.jpg") == 400  # raso demais
    assert tirar(f"{PASTA_AIRFRYER}/*.jpg") == 400
    assert tirar(f"{PASTA_AIRFRYER}/../frente.jpg") == 400
    assert tirar(f"{PASTA_AIRFRYER}/fr\x01ente.jpg") == 400
    assert m.lixeira == []
    assert tirar(f"{PASTA_AIRFRYER}/frente.jpg") == 200
    assert [o for o, _ in m.lixeira] == [f"{PASTA_AIRFRYER}/frente.jpg"]
    assert f"{PASTA_AIRFRYER}/sub/x.jpg" in m.arquivos


# ─────────────────────────────────────────────── o PDF do "Usar fator"


async def test_usar_fator_sobe_o_pdf_da_simulacao(
    db, client, make_user, auth_as, mega, monkeypatch
):
    anbo = await _fornecedor(db, "anbolife")
    a = await _item(
        db, fornecedor_id=anbo.id, valor_usd=Decimal("19.30"), valor_brl=Decimal("240.00")
    )
    await _editor(db, make_user, auth_as)
    montados: list[dict] = []
    original = cotacao_fotos.simulacao_pdf.montar_pdf

    def espiao(sim, **kw):
        montados.append({"sim": sim, **kw})
        return original(sim, **kw)

    monkeypatch.setattr(cotacao_fotos.simulacao_pdf, "montar_pdf", espiao)

    corpo_fator = {"quantidade": 2270, "proprio": {"cambio": 5.70}}
    r = await client.post(f"{URL}/{a.id}/usar-fator", json=corpo_fator)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["pdf"] == {"ok": True, "nome": NOME_PDF, "aviso": None}
    assert corpo["item"]["arquivos"] == 1 and corpo["item"]["fator"] == 2.0347
    pdf = mega.arquivos[f"{PASTA_AIRFRYER}/{NOME_PDF}"]
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        texto = " ".join(doc[0].get_text().split())
    for pedaco in ("Simulação de Importação · Cotação", "anbolife", "US$ 19,30", "2,03"):
        assert pedaco in texto, pedaco
    assert "Outras Taxas" not in texto
    (m,) = montados
    assert m["titulo"] == "Simulação de Importação · Cotação"
    assert dict(m["cabecalho"]) == {
        "Produto": "airfryer vidro UAF001 M1 110/220v",
        "Fornecedor": "anbolife",
        "Depto.": "Eletro",
        "Data": "16/12/2026",
    }
    assert dict(m["mercadoria"]) == {
        "Valor USD": "US$ 19,30",
        "MOQ (quantidade)": "2.270",
        "Taxa de Câmbio": "5,7000 (digitado neste produto)",
        "Fator": "2,03",
        "Preço base": "R$ 240,00 (não muda com o fator)",
    }
    assert (m["sim"].taxa_cambio, m["sim"].quantidade) == (5.7, 2270)
    r = await client.get(f"{URL}/{a.id}/arquivos")
    assert [(x["nome"], x["tipo"]) for x in r.json()["arquivos"]] == [(NOME_PDF, "pdf")]

    # Cada simulação é um PDF a mais; o do câmbio do dia diz a data do PTAX.
    r = await client.post(f"{URL}/{a.id}/usar-fator", json={"quantidade": 2270})
    assert r.json()["pdf"]["ok"] and r.json()["item"]["arquivos"] == 2
    assert dict(montados[-1]["mercadoria"])["Taxa de Câmbio"] == "5,7691 (PTAX venda 16/12/2026)"

    # MEGA fora: o fator fica gravado e a resposta avisa que o PDF não subiu.
    mega.fora_do_ar = True
    r = await client.post(
        f"{URL}/{a.id}/usar-fator", json={"quantidade": 1000, "proprio": {"cambio": 5.5}}
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["pdf"]["ok"], corpo["pdf"]["nome"]) == (False, None)
    assert corpo["pdf"]["aviso"].startswith("O fator foi gravado, mas o PDF não subiu para o MEGA")
    assert corpo["item"]["moq"] == 1000 and corpo["item"]["arquivos"] == 2
    row = await db.get(CotacaoItem, a.id, populate_existing=True)
    assert row.moq == 1000 and row.simulador_proprio == {"cambio": 5.5}


async def test_sem_produto_nao_anexa_e_o_pdf_avisa(db, client, make_user, auth_as, mega):
    """Correção da revisão da junção: a linha sem Produto não ganha a pasta "sem nome" (seria a
    mesma de todas as linhas sem nome, e as fotos ficariam nela depois de dar nome ao produto)."""
    a = await _item(db, produto="", valor_usd=Decimal("19.30"))
    await _editor(db, make_user, auth_as)
    r = await client.post(f"{URL}/{a.id}/arquivos", files=_arquivos("frente.jpg"))
    assert r.status_code == 422
    assert r.json()["detail"] == {
        "code": "sem_produto",
        "message": cotacao_fotos.MENSAGEM_SEM_PRODUTO,
    }
    assert mega.chamadas == []
    assert (await db.get(CotacaoItem, a.id, populate_existing=True)).pasta_mega is None

    # Usar fator sem Produto: o fator fica gravado; o PDF não vai, com o aviso.
    corpo_fator = {"quantidade": 2270, "proprio": {"cambio": 5.70}}
    r = await client.post(f"{URL}/{a.id}/usar-fator", json=corpo_fator)
    assert r.status_code == 200, r.text
    assert r.json()["pdf"] == {
        "ok": False,
        "nome": None,
        "aviso": "O fator foi gravado, mas o PDF não foi para as Fotos: dê um nome ao produto.",
    }
    assert r.json()["item"]["fator"] == 2.0347 and r.json()["item"]["arquivos"] == 0
    assert mega.chamadas == []
    assert await db.scalar(select(func.count()).select_from(CotacaoArquivo)) == 0

    # Com o nome, a pasta é a do produto.
    r = await client.patch(f"{URL}/{a.id}", json={"produto": "airfryer vidro UAF001 M1 110/220v"})
    assert r.status_code == 200, r.text
    r = await client.post(f"{URL}/{a.id}/arquivos", files=_arquivos("frente.jpg"))
    assert r.status_code == 200, r.text
    assert r.json()["pasta"] == PASTA_AIRFRYER
    assert (await db.get(CotacaoItem, a.id, populate_existing=True)).pasta_mega == PASTA_AIRFRYER

    # true/false no `proprio` do Usar fator não viram 1/0 (correção da revisão da junção).
    r = await client.post(
        f"{URL}/{a.id}/usar-fator", json={"quantidade": 10, "proprio": {"cambio": True}}
    )
    assert r.status_code == 422


async def test_pdf_espera_pouco_pelo_mega(db, client, make_user, auth_as, mega, monkeypatch):
    """Correção da revisão da junção: o PDF do Usar fator não espera 1 h pelo MEGA (o envio segura
    a trava da pasta e a conexão do banco); as fotos da janela seguem com o tempo das Fotos."""
    tempos: list[float | None] = []

    async def espiao(method: str, path: str, **kw: Any) -> dict:
        if path == "/upload":
            tempos.append(kw.get("timeout"))
        return await mega.request(method, path, **kw)

    monkeypatch.setattr("app.services.cotacao_fotos.sidecar_request", espiao)
    a = await _item(db, valor_usd=Decimal("19.30"))
    await _editor(db, make_user, auth_as)
    r = await client.post(f"{URL}/{a.id}/arquivos", files=_arquivos("frente.jpg"))
    assert r.status_code == 200, r.text
    r = await client.post(f"{URL}/{a.id}/usar-fator", json={"quantidade": 2270})
    assert r.status_code == 200 and r.json()["pdf"]["ok"], r.text
    assert tempos == [cotacao_fotos.TIMEOUT_FOTOS_S, cotacao_fotos.TIMEOUT_PDF_S] == [3600.0, 60.0]


async def test_pasta_cotacao_nao_vira_pasta_de_produto(db, client, make_user, auth_as, mega):
    """Correção da revisão da junção: depois do 1º envio, /uranyx/Cotação, /Celular/Cotação e
    /Malas/Cotação não aparecem em Tabela de Preços › ligar pasta (a listagem de 2 níveis a partir
    de "/" via a "Cotação" como folha), como a "Embalagens"."""
    from app.routers.pricing_mega import _pastas_folha

    mega.arquivo("/uranyx/airfryer vidro UAF001/frente.jpg")  # a pasta de produto de verdade
    await _editor(db, make_user, auth_as, perms=EDITAR)
    for categoria in ("eletro", "mala", "celular"):
        a = await _item(db, categoria=categoria, produto=f"produto {categoria}")
        r = await client.post(f"{URL}/{a.id}/arquivos", files=_arquivos("frente.jpg"))
        assert r.status_code == 200, r.text
    assert {k.rsplit("/", 2)[0] for k in mega.arquivos if "Cota" in k} == {
        "/uranyx/Cotação",
        "/Malas/Cotação",
        "/Celular/Cotação",
    }
    pastas = [p["path"] for p in _pastas_folha(SIDECAR.folders("/", 2, 0, None))]
    assert pastas == ["/uranyx/airfryer vidro UAF001"], pastas


async def test_nomes_de_pasta_e_de_arquivo():
    assert cotacao_fotos.nome_de_pasta("mala 20/24 PP") == "mala 20-24 PP"
    assert cotacao_fotos.nome_de_pasta('  a:b*c?"d<e>f|g  ') == "a-b-c--d-e-f-g"
    assert cotacao_fotos.nome_de_pasta("") == "sem nome"
    assert cotacao_fotos.nome_de_pasta("termina com ponto.") == "termina com ponto"
    assert cotacao_fotos.nome_de_arquivo("C:\\fakepath\\foto 1.jpg") == "foto 1.jpg"
    assert cotacao_fotos.nome_de_arquivo("../../x.jpg") == "x.jpg"
    assert cotacao_fotos.nome_de_arquivo("") == "arquivo"
    longo = cotacao_fotos.nome_de_arquivo("a" * 300 + ".jpeg")
    assert len(longo) == 150 and longo.endswith(".jpeg")
    assert cotacao_fotos.nome_do_pdf(2.0347, Decimal("1234.5"), 12345, date(2026, 1, 2)) == (
        "Simulação · fator 2,03 · US$ 1.234,50 × 12.345 · 02-01-2026.pdf"
    )


# ─────────────────────────────────────────────── permissões e a cerca dos centros


async def test_quem_so_ve_olha_e_nao_muda(db, client, make_user, auth_as, mega):
    a = await _item(db)
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    r = await client.post(f"{URL}/{a.id}/arquivos", files=_arquivos("frente.jpg"))
    (arq,) = r.json()["arquivos"]

    await _editor(db, make_user, auth_as, perms=VER)
    r = await client.get(f"{URL}/{a.id}/arquivos")
    assert r.status_code == 200 and r.json()["pode_editar"] is False
    r = await client.get(f"{URL}/{a.id}/arquivos/{arq['id']}", params={"miniatura": 1})
    assert r.status_code == 200
    assert (
        await client.post(f"{URL}/{a.id}/arquivos", files=_arquivos("x.jpg"))
    ).status_code == 403
    assert (await client.delete(f"{URL}/{a.id}/arquivos/{arq['id']}")).status_code == 403
    assert len(mega.arquivos) == 1


async def test_cerca_dos_centros_nas_fotos(
    db,
    client,
    make_user,
    auth_as,
    mega,
    cena,  # noqa: F811
):
    eletro = await _item(db)
    mala = await _item(db, categoria="mala", produto="mala 20/24 PP")
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    r = await client.post(f"{URL}/{eletro.id}/arquivos", files=_arquivos("frente.jpg"))
    (arq,) = r.json()["arquivos"]

    marrocos = await _pessoa(db, make_user, _ids(cena, "mala"), EDITAR)
    auth_as(marrocos)
    for r in (
        await client.get(f"{URL}/{eletro.id}/arquivos"),
        await client.post(f"{URL}/{eletro.id}/arquivos", files=_arquivos("x.jpg")),
        await client.get(f"{URL}/{eletro.id}/arquivos/{arq['id']}"),
        await client.delete(f"{URL}/{eletro.id}/arquivos/{arq['id']}"),
    ):
        assert (r.status_code, r.json()) == (403, FORA)
    # A da Mala, sim (com o "/" do produto virando "-" na pasta).
    r = await client.post(f"{URL}/{mala.id}/arquivos", files=_arquivos("x.jpg"))
    assert r.status_code == 200, r.text
    assert r.json()["pasta"] == "/Malas/Cotação/mala 20-24 PP"
    assert set(mega.arquivos) == {
        f"{PASTA_AIRFRYER}/frente.jpg",
        "/Malas/Cotação/mala 20-24 PP/x.jpg",
    }


# ─────────────────────────────────────────────── a migration 0681 com os arquivos


async def test_migration_0681_cria_os_arquivos(db, matriz_limpa):  # noqa: F811
    mod = _carregar(ARQUIVO_0681, "m0681c")
    mod.SCHEMA = Base.metadata.schema
    s = {"s": Base.metadata.schema}
    colunas = text(
        "SELECT table_name, column_name, data_type, is_nullable, column_default"
        " FROM information_schema.columns WHERE table_schema = :s"
        " AND table_name IN ('cotacao_itens', 'cotacao_arquivos') ORDER BY 1, 2"
    )
    indices = text(
        "SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = :s"
        " AND tablename IN ('cotacao_itens', 'cotacao_arquivos') ORDER BY 1, 2"
    )
    restricoes = text(
        "SELECT t.relname, c.conname, c.contype::text, pg_get_constraintdef(c.oid)"
        " FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid"
        " JOIN pg_namespace n ON n.oid = t.relnamespace"
        " WHERE n.nspname = :s AND t.relname IN ('cotacao_itens', 'cotacao_arquivos')"
        " ORDER BY 1, 2"
    )

    async def foto():
        return [(await db.execute(q, s)).all() for q in (colunas, indices, restricoes)]

    do_model = await foto()
    assert any(c[1] == "pasta_mega" for c in do_model[0])
    await _rodar(db, mod, "downgrade")
    assert await foto() == [[], [], []]
    await _rodar(db, mod, "upgrade")
    assert await foto() == do_model
