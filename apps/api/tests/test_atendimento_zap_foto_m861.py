# ruff: noqa: S105, S106, F811, E501  (segredos de teste; fixtures do apoio; frases dos casos)
"""M-861 (Harry 13/12/2026): a foto do perfil do WhatsApp Business na Meta.

A Meta é de MENTIRA (`tests/zap_apoio.GraphFalso`): a chamada não prevista reprova.

O que se garante (os CONFERIR do texto):
(1) chave desligada (como sobe): o Trocar no 3440 grava no DaVinci, a coluna diz "Desligado" e
    NADA chama a Meta; o Reenviar é recusado (409 foto_desligada);
(2)/(3) chave ligada: o Trocar do símbolo de número ligado e o do logo da marca cujo fone é número
    ligado mandam a foto sozinhos (upload → "h" → whatsapp_business_profile só com o handle); a
    imagem é PNG 640×640 de fundo branco; a célula fica "Enviada" com a hora;
(4) marca sem logo: "Sem símbolo", nada enviado;
(5) número sem ligação: "—", nenhuma chamada;
(6)/(7) a Meta recusa: "Erro" com a frase (sem permissão: "Erro: sem permissão na Meta"); o símbolo
    no DaVinci fica trocado;
(8) não administrador: não reenvia;
(9) dois cliques: um envio só.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import fitz
import pytest
from sqlalchemy import update

from app.models.atendimento_zap_linha import AtendimentoZapLinha
from app.services.atendimento import zap_foto
from tests.test_atendimento_servidor_m855 import (  # noqa: F401  (fixtures: admin, zap_aberto)
    CELULAR,
    PODE_TUDO,
    ZAP,
    _arquivo,
    _carga,
    _cena,
    _linha,
    admin,
    zap_aberto,
)
from tests.zap_apoio import APP_ID, graph, zap  # noqa: F401  (fixtures: graph, zap)

pytestmark = pytest.mark.asyncio

V = "v26.0"
PNID = {"0710": "930000000000000", "3440": "930000000000001", "0424": "930000000000002"}


def _png(largura: int = 300, altura: int = 100) -> bytes:
    """Um PNG de verdade (largo, transparente, um retângulo vermelho)."""
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, largura, altura), True)
    pix.clear_with(0)
    for x in range(20, largura - 20):
        for y in range(10, altura - 10):
            pix.set_pixel(x, y, (220, 30, 30, 255))
    return pix.tobytes("png")


@pytest.fixture
def foto_ligada(monkeypatch, zap_aberto):
    monkeypatch.setattr(zap_aberto.settings, "zap_foto_perfil_ativo", True)
    # A foto exige também a chave do cadastro do Zap (como o Testar conexão).
    monkeypatch.setattr(zap_aberto.settings, "atendimento_zap_cadastro_ativo", True)
    return zap_aberto


def _meta_aceita(graph, pnid: str, *, h: str = "h-de-mentira") -> None:
    graph.quando("POST", f"/{V}/{APP_ID}/uploads", {"id": "upload:sessao1"})
    graph.quando("POST", f"/{V}/upload:sessao1", {"h": h})
    graph.quando("POST", f"/{V}/{pnid}/whatsapp_business_profile", {"success": True})


async def _tela(client) -> dict:
    r = await client.get(f"{ZAP}/numeros")
    assert r.status_code == 200, r.text
    return r.json()


async def _foto(client, fim: str) -> dict:
    return next(x for x in (await _tela(client))["linhas"] if x["final"] == fim)["foto"]


async def test_chave_nasce_desligada():
    from app.config import Settings

    assert Settings.model_fields["zap_foto_perfil_ativo"].default is False


async def test_desligada_trocar_grava_e_nada_vai_a_meta(client, db, admin, zap_aberto, graph):
    await _cena(db, admin)
    await _carga(db)
    linha = await _linha(db, "3440")
    r = await client.put(f"{ZAP}/numeros/{linha.id}/simbolo", files=_arquivo(_png()))
    assert r.status_code == 200
    assert r.json()["simbolo"]  # gravou no DaVinci
    assert r.json()["foto"]["estado"] == "desligado"
    tela = await _tela(client)
    assert tela["chaves"]["foto_perfil"] is False
    estados = {x["final"]: x["foto"]["estado"] for x in tela["linhas"]}
    assert estados["3440"] == "desligado" and estados["1532"] == "sem_meta"
    r = await client.post(f"{ZAP}/numeros/{linha.id}/foto")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "foto_desligada"
    assert graph.chamadas == []


async def test_ligada_trocar_o_simbolo_manda_a_foto(client, db, admin, foto_ligada, graph):
    await _cena(db, admin)
    await _carga(db)
    _meta_aceita(graph, PNID["3440"])
    linha = await _linha(db, "3440")
    r = await client.put(f"{ZAP}/numeros/{linha.id}/simbolo", files=_arquivo(_png()))
    assert r.status_code == 200
    caminhos = [c.url.path for c in graph.chamadas]
    assert caminhos == [
        f"/{V}/{APP_ID}/uploads",
        f"/{V}/upload:sessao1",
        f"/{V}/{PNID['3440']}/whatsapp_business_profile",
    ]
    for c in graph.chamadas:
        assert "token" not in str(c.url).lower()  # o token vai no header
        assert c.headers["authorization"].startswith("OAuth ")
    abrir, subir, gravar = graph.chamadas
    assert abrir.url.params["file_type"] == "image/png"
    assert subir.headers["file_offset"] == "0"
    pix = fitz.Pixmap(subir.content)
    assert (pix.width, pix.height, pix.alpha) == (640, 640, 0)
    assert pix.pixel(2, 2) == (255, 255, 255)  # fundo branco (era transparente)
    assert pix.pixel(320, 320) == (220, 30, 30)  # o desenho no meio
    assert pix.pixel(320, 10) == (255, 255, 255)  # largo: cabe sem cortar
    assert json.loads(gravar.content) == {
        "messaging_product": "whatsapp",
        "profile_picture_handle": "h-de-mentira",
    }
    foto = await _foto(client, "3440")
    assert foto["estado"] == "enviada" and foto["em"]
    # Reenviar manda de novo (a hora muda)
    r = await client.post(f"{ZAP}/numeros/{linha.id}/foto")
    assert r.status_code == 200 and r.json()["foto"]["estado"] == "enviada"
    assert len(graph.chamadas) == 6
    # Tirar o símbolo não envia
    r = await client.delete(f"{ZAP}/numeros/{linha.id}/simbolo")
    assert r.status_code == 200 and len(graph.chamadas) == 6
    assert r.json()["foto"]["estado"] == "sem_simbolo"


async def test_marca_sem_logo_e_sem_simbolo_e_o_logo_novo_manda(
    client, db, admin, foto_ligada, graph
):
    cena = await _cena(db, admin)
    await _carga(db)
    linha = await _linha(db, "0710")  # o número da charlots (sem logo próprio)
    assert (await _foto(client, "0710"))["estado"] == "sem_simbolo"
    r = await client.post(f"{ZAP}/numeros/{linha.id}/foto")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "sem_simbolo"
    assert graph.chamadas == []
    _meta_aceita(graph, PNID["0710"])
    charlots = cena["marcas"]["charlots"]
    r = await client.post(f"/api/marcas/{charlots.id}/logo", files=_arquivo(_png(600, 120)))
    assert r.status_code == 200, r.text
    assert len(graph.chamadas) == 3
    assert (await _foto(client, "0710"))["estado"] == "enviada"
    # marca cujo fone não é número ligado: nada (uranyx 7003 sem Meta)
    r = await client.put(f"/api/marcas/{cena['marcas']['uranyx'].id}/logo", files=_arquivo(_png()))
    assert r.status_code == 200 and len(graph.chamadas) == 3


async def test_sem_ligacao_nunca_chama(client, db, admin, foto_ligada, graph):
    await _cena(db, admin)
    await _carga(db)
    for fim in ("1532", "7003", "0970", "2124", "0779"):
        linha = await _linha(db, fim)
        r = await client.post(f"{ZAP}/numeros/{linha.id}/foto")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "sem_meta", fim
        assert (await _foto(client, fim))["estado"] == "sem_meta"
    linha = await _linha(db, "1532")
    assert (
        await client.put(f"{ZAP}/numeros/{linha.id}/simbolo", files=_arquivo(_png()))
    ).status_code == 200
    assert graph.chamadas == []


@pytest.mark.parametrize(
    ("corpo", "frase"),
    [
        ({"error": {"code": 200, "message": "Permissions error"}}, "Erro: sem permissão na Meta"),
        (
            {"error": {"code": 10, "message": "Application does not have permission"}},
            "Erro: sem permissão na Meta",
        ),
        ({"error": {"code": 131000, "message": "Something went wrong"}}, "Erro: "),
    ],
)
async def test_meta_recusa_vira_erro_e_o_simbolo_fica(
    client, db, admin, foto_ligada, graph, corpo, frase
):
    await _cena(db, admin)
    await _carga(db)
    graph.quando("POST", f"/{V}/{APP_ID}/uploads", {"id": "upload:sessao1"})
    graph.quando("POST", f"/{V}/upload:sessao1", {"h": "h1"})
    graph.quando("POST", f"/{V}/{PNID['0424']}/whatsapp_business_profile", (400, corpo))
    linha = await _linha(db, "0424")
    r = await client.put(f"{ZAP}/numeros/{linha.id}/simbolo", files=_arquivo(_png()))
    assert r.status_code == 200  # o Trocar não trava
    foto = await _foto(client, "0424")
    assert foto["estado"] == "erro" and foto["mensagem"].startswith(frase)
    assert "token" not in (foto["mensagem"] or "").lower()
    assert (await _linha(db, "0424")).simbolo_mime == "image/png"


async def test_dois_cliques_um_envio(client, db, admin, foto_ligada, graph):
    await _cena(db, admin)
    await _carga(db)
    linha = await _linha(db, "3440")
    await db.execute(
        update(AtendimentoZapLinha)
        .where(AtendimentoZapLinha.id == linha.id)
        .values(
            simbolo=_png(),
            simbolo_mime="image/png",
            foto_status="enviando",
            foto_tentativa_em=datetime.now(UTC),
        )
    )
    await db.commit()
    assert (await _foto(client, "3440"))["estado"] == "enviando"
    r = await client.post(f"{ZAP}/numeros/{linha.id}/foto")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "foto_enviando"
    assert graph.chamadas == []
    # "enviando" preso (o processo caiu): passa
    await db.execute(
        update(AtendimentoZapLinha)
        .where(AtendimentoZapLinha.id == linha.id)
        .values(foto_tentativa_em=datetime.now(UTC) - timedelta(minutes=10))
    )
    await db.commit()
    _meta_aceita(graph, PNID["3440"])
    r = await client.post(f"{ZAP}/numeros/{linha.id}/foto")
    assert r.status_code == 200 and r.json()["foto"]["estado"] == "enviada"


async def test_nao_administrador_nao_reenvia(
    client, db, admin, foto_ligada, graph, make_user, auth_as
):
    await _cena(db, admin)
    await _carga(db)
    linha = await _linha(db, "3440")
    auth_as(await make_user(permissions=PODE_TUDO))
    r = await client.post(f"{ZAP}/numeros/{linha.id}/foto")
    assert r.status_code in (403, 404)
    assert graph.chamadas == []


def test_preparar_e_caixa():
    x0, y0, x1, y1 = zap_foto.caixa(300, 100)
    assert round(x0 + x1) == 640 and round(y0 + y1) == 640  # centralizado
    assert ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 < 640  # cabe no círculo
    assert abs((x1 - x0) / (y1 - y0) - 3) < 1e-6  # sem esticar
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#00f"/></svg>'
    pix = fitz.Pixmap(zap_foto.preparar(svg, "image/svg+xml"))
    assert (pix.width, pix.height) == (640, 640) and pix.pixel(320, 320) == (0, 0, 255)
    with pytest.raises(ValueError):
        zap_foto.preparar(b"nao-e-imagem", "image/png")


async def test_estado_por_ordem(monkeypatch):
    linha = AtendimentoZapLinha(telefone="11930003440")
    assert zap_foto.estado(linha, tem_meta=False, tem_imagem=True)["estado"] == "sem_meta"
    assert zap_foto.estado(linha, tem_meta=True, tem_imagem=True)["estado"] == "desligado"
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "zap_foto_perfil_ativo", True)
    # sem a chave do cadastro do Zap, a foto continua desligada
    assert zap_foto.estado(linha, tem_meta=True, tem_imagem=True)["estado"] == "desligado"
    monkeypatch.setattr(get_settings(), "atendimento_zap_cadastro_ativo", True)
    assert zap_foto.estado(linha, tem_meta=True, tem_imagem=False)["estado"] == "sem_simbolo"
    assert zap_foto.estado(linha, tem_meta=True, tem_imagem=True)["estado"] == "nao_enviada"
    linha.foto_status, linha.foto_mensagem = "erro", "Erro: x"
    assert zap_foto.estado(linha, tem_meta=True, tem_imagem=True) == {
        "estado": "erro",
        "em": None,
        "mensagem": "Erro: x",
    }


# ---------------------------------------------------------------- os achados da revisão


async def test_conta_sem_token_vira_erro_na_linha_sem_500(client, db, admin, foto_ligada, graph):
    """A conta com a conexão caída (o Testar marcou): o Reenviar não dá 500 nem fica "Enviando…";
    a célula diz a frase nossa e nada vai para a Meta."""
    from app.models import AtendimentoZapConta

    await _cena(db, admin)
    await _carga(db)
    await db.execute(update(AtendimentoZapConta).values(status="token_invalido"))
    await db.commit()
    linha = await _linha(db, "3440")
    await db.execute(
        update(AtendimentoZapLinha)
        .where(AtendimentoZapLinha.id == linha.id)
        .values(simbolo=_png(), simbolo_mime="image/png")
    )
    await db.commit()
    r = await client.post(f"{ZAP}/numeros/{linha.id}/foto")
    assert r.status_code == 200, r.text
    foto = r.json()["foto"]
    assert foto["estado"] == "erro" and "token novo" in foto["mensagem"]
    assert graph.chamadas == []


async def test_cadastro_do_zap_desligado_segura_a_foto(
    client, db, admin, foto_ligada, graph, monkeypatch
):
    """Tudo que fala com a Meta pelo cadastro exige a chave do cadastro: com ela desligada a foto
    também fica desligada (nem o Trocar nem um POST direto chamam a Meta)."""
    await _cena(db, admin)
    await _carga(db)
    monkeypatch.setattr(foto_ligada.settings, "atendimento_zap_cadastro_ativo", False)
    assert zap_foto.ligado() is False
    linha = await _linha(db, "3440")
    r = await client.put(f"{ZAP}/numeros/{linha.id}/simbolo", files=_arquivo(_png()))
    assert r.status_code in (200, 403, 409)
    r = await client.post(f"{ZAP}/numeros/{linha.id}/foto")
    assert r.status_code in (403, 409)
    assert graph.chamadas == []


@pytest.mark.parametrize(
    ("resposta", "frase"),
    [
        (
            (400, {"error": {"code": 131000, "message": "Something went wrong <b>cru</b>"}}),
            "Erro: a Meta recusou a foto (código 131000)",
        ),
        ({"success": False}, "Erro: a Meta não confirmou a foto"),
    ],
)
async def test_frase_e_nossa_e_success_false_e_erro(
    client, db, admin, foto_ligada, graph, resposta, frase
):
    await _cena(db, admin)
    await _carga(db)
    graph.quando("POST", f"/{V}/{APP_ID}/uploads", {"id": "upload:sessao1"})
    graph.quando("POST", f"/{V}/upload:sessao1", {"h": "h1"})
    graph.quando("POST", f"/{V}/{PNID['3440']}/whatsapp_business_profile", resposta)
    linha = await _linha(db, "3440")
    await client.put(f"{ZAP}/numeros/{linha.id}/simbolo", files=_arquivo(_png()))
    foto = await _foto(client, "3440")
    assert foto["estado"] == "erro"
    assert foto["mensagem"] == frase
    assert "cru" not in foto["mensagem"] and "Something" not in foto["mensagem"]


def test_webp_tem_frase_propria():
    with pytest.raises(ValueError, match="WebP"):
        zap_foto.preparar(b"RIFF....WEBPVP8 ", "image/webp")


async def test_imagem_trocada_depois_do_envio_volta_a_nao_enviada(monkeypatch, foto_ligada):
    """Enviada às 10h; o símbolo trocou às 11h (ex.: com a chave desligada): a Meta está com a
    velha — a coluna volta a "—" com o Reenviar."""
    dez = datetime(2026, 12, 13, 10, tzinfo=UTC)
    linha = AtendimentoZapLinha(
        telefone="1", foto_status="enviada", foto_enviada_em=dez, foto_tentativa_em=dez
    )
    assert (
        zap_foto.estado(linha, tem_meta=True, tem_imagem=True, imagem_em=dez)["estado"] == "enviada"
    )
    onze = dez + timedelta(hours=1)
    assert (
        zap_foto.estado(linha, tem_meta=True, tem_imagem=True, imagem_em=onze)["estado"]
        == "nao_enviada"
    )


async def test_troca_no_meio_do_envio_manda_a_nova(
    client, db, admin, foto_ligada, graph, monkeypatch
):
    """Trocar A e, durante o envio, B: o fim do envio vê a imagem nova e manda B (uma vez)."""
    from app.services.atendimento import zap_api

    await _cena(db, admin)
    await _carga(db)
    linha = await _linha(db, "3440")
    await db.execute(
        update(AtendimentoZapLinha)
        .where(AtendimentoZapLinha.id == linha.id)
        .values(simbolo=_png(300, 100), simbolo_mime="image/png")
    )
    await db.commit()
    enviados: list[bytes] = []

    async def subir(app_id, token, png, *, cliente):
        enviados.append(png)
        if len(enviados) == 1:  # o outro Trocar grava B no meio do primeiro envio
            from app import db as _db

            async with _db.SessionLocal() as outra:
                await outra.execute(
                    update(AtendimentoZapLinha)
                    .where(AtendimentoZapLinha.id == linha.id)
                    .values(simbolo=_png(100, 300))
                )
                await outra.commit()
        return "h-" + str(len(enviados))

    monkeypatch.setattr(zap_api, "subir_foto_perfil", subir)
    graph.quando("POST", f"/{V}/{PNID['3440']}/whatsapp_business_profile", {"success": True})
    r = await client.post(f"{ZAP}/numeros/{linha.id}/foto")
    assert r.status_code == 200 and r.json()["foto"]["estado"] == "enviada"
    assert len(enviados) == 2 and enviados[0] != enviados[1]
