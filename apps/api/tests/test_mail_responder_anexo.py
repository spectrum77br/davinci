"""PDF (e foto) na resposta de e-mail da conversa da PONTE (02/12/2026).

O Eduardo: "nos e-mails, o atendimento tem que deixar anexar arquivo PDF" — a
equipe: "não consigo anexar arquivos pdf no e-mail" (a etiqueta de postagem da
devolução). O botão "Anexar" (e o "NF") da conversa de e-mail da ponte manda
o arquivo NO MESMO e-mail da resposta: POST /conversas/{id}/foto → `enviar.
enviar_foto` → `responder.enfileirar_resposta` → o job da fila da Central com
`attachments` (o formato do compositor), que o Mac pega pelo lease.

Postgres local de verdade + HTTP em processo; nunca conta do Tuta nem envio.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from app.models import AtendimentoMensagem, MailMailbox
from app.security.cipher import decrypt_json
from app.services.atendimento import foto
from tests.test_mail_ponte import TOKEN_GERAL, rodar
from tests.test_mail_ponte import (
    _config as _config_ponte,  # noqa: F401 — a config autouse da ponte vale aqui
)
from tests.test_mail_ponte import cena as cena  # noqa: F401 — o mundo da ponte
from tests.test_mail_responder import _conversa_do_email, _jobs, _ligar_envio
from tests.test_mail_responder import admin as admin  # noqa: F401

API = "/api/atendimento"
MAIL = "/api/mail"
PDF = "application/pdf"


def _pdf(texto: str = "Etiqueta de postagem") -> bytes:
    import pymupdf

    doc = pymupdf.open()
    pagina = doc.new_page()
    pagina.insert_text((72, 72), texto)
    dados = doc.tobytes()
    doc.close()
    return dados


def _png() -> bytes:
    import pymupdf

    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
    pix.clear_with(200)
    return pix.tobytes("png")


async def _anexar(client, conversa_id, arquivos, legenda="Segue a etiqueta da devolução.", **form):
    dados = {**({"legenda": legenda} if legenda is not None else {}), **form}
    return await client.post(
        f"{API}/conversas/{conversa_id}/foto",
        data=dados,
        files=[("arquivo", a) for a in arquivos],
    )


async def test_pdf_offline_espera_a_ponte_e_vai_no_email_com_o_nome(db, cena, client, admin):
    mid, conversa_id = await _conversa_do_email(db, cena, assunto="Devolução do pedido")
    await _ligar_envio(db, cena.geral)
    caixa = await db.get(MailMailbox, cena.geral.id)
    caixa.state, caixa.agent_can_send = "error", False
    await db.commit()
    pdf = _pdf()
    r = await _anexar(client, conversa_id, [("Etiqueta de devolução.pdf", pdf, PDF)])
    assert r.status_code == 200, r.text
    msg = r.json()["mensagem"]
    assert msg["status"] == "enviando" and msg["tipo"] == "arquivo"
    assert msg["texto"] == "Segue a etiqueta da devolução."
    assert msg["anexos"] == [
        {"tipo": "arquivo", "nome": "Etiqueta_de_devolucao.pdf", "mime": PDF, "tamanho": len(pdf)}
    ]
    [job] = await _jobs(db)
    assert job.status == "queued" and job.message_id == mid and str(job.request_id) == msg["id"]
    carga = decrypt_json(job.content_enc)
    # O MESMO e-mail da resposta de texto: alias que recebeu, Re:, assinatura e citação.
    assert carga["from_address"] == "21max@tuta.com" and carga["to"] == "maria@gmail.com"
    assert carga["subject"] == "Re: Devolução do pedido"
    assert carga["text"].startswith("Segue a etiqueta da devolução.\n\nAtenciosamente,\n")
    # O arquivo de verdade, como o compositor manda: PDF, com o nome.
    [anexo] = carga["attachments"]
    assert anexo["filename"] == "Etiqueta_de_devolucao.pdf" and anexo["content_type"] == PDF
    assert base64.b64decode(anexo["data_base64"]) == pdf
    nossa = await db.get(AtendimentoMensagem, UUID(msg["id"]))
    assert nossa.payload["foto"]["sha256"] and nossa.payload["mail_envio"]["job_id"] == str(job.id)
    # O Mac pega pelo lease (contrato v1): o job com anexo vai sozinho, com o arquivo.
    agente = f"{MAIL}/agent/{cena.geral.id}"
    cab = {"Authorization": f"Bearer {TOKEN_GERAL}"}
    r = await client.post(f"{agente}/outbox/lease", json={}, headers=cab)
    assert r.status_code == 200 and r.json()["jobs"] == []
    r = await _anexar(client, conversa_id, [("Etiqueta.pdf", pdf, PDF)])
    assert r.status_code == 409
    assert len(await _jobs(db)) == 1
    r = await client.post(
        f"{agente}/heartbeat", json={"state": "online", "can_send": True}, headers=cab
    )
    assert r.status_code == 200, r.text
    r = await client.post(f"{agente}/outbox/lease", json={}, headers=cab)
    assert r.status_code == 200, r.text
    [tarefa] = r.json()["jobs"]
    assert tarefa["attachments"] == carga["attachments"]
    assert "action" not in tarefa  # resposta, não compositor: as regras do lease de sempre
    r = await client.post(
        f"{agente}/outbox/{tarefa['id']}/receipt",
        json={"lease_token": tarefa["lease_token"], "status": "sent", "message_id": "<x@tuta.com>"},
        headers=cab,
    )
    assert r.status_code == 200, r.text
    assert (await rodar(db))["envios"] == 1
    await db.refresh(nossa)
    assert nossa.status == "enviada"
    # A caixa crua da Central mostra o nome do arquivo da resposta.
    r = await client.get(f"{MAIL}/messages/{mid}")
    assert r.status_code == 200, r.text
    [saida] = r.json()["outbox"]
    assert saida["attachments"] == [
        {"filename": "Etiqueta_de_devolucao.pdf", "content_type": PDF, "size": len(pdf)}
    ]


async def test_painel_libera_o_anexo_no_email_da_ponte(db, cena, client, admin):
    _, conversa_id = await _conversa_do_email(db, cena)
    await _ligar_envio(db, cena.geral)
    r = await client.get(f"{API}/conversas/{conversa_id}/painel")
    assert r.status_code == 200, r.text
    ef = r.json()["envio_foto"]
    assert ef["pode"] is True, ef
    assert ef["pdf"] == "arquivo" and ef["legenda_obrigatoria"] is True
    assert ef["numa_mensagem"] is True and ef["max_anexos"] == foto.MAX_ANEXOS_NUMA_MENSAGEM
    assert ef["video"] is False and "vídeo" in ef["video_motivo"]


async def test_pdf_e_foto_juntos_num_email(db, cena, client, admin):
    _, conversa_id = await _conversa_do_email(db, cena)
    await _ligar_envio(db, cena.geral)
    pdf, png = _pdf(), _png()
    r = await _anexar(client, conversa_id, [("a.pdf", pdf, PDF), ("foto.png", png, "image/png")])
    assert r.status_code == 200, r.text
    [job] = await _jobs(db)
    anexos = decrypt_json(job.content_enc)["attachments"]
    assert [(a["filename"], a["content_type"]) for a in anexos] == [
        ("a.pdf", PDF),
        ("foto.png", "image/png"),
    ]
    assert base64.b64decode(anexos[1]["data_base64"]) == png


async def test_sem_texto_nao_sai(db, cena, client, admin):
    _, conversa_id = await _conversa_do_email(db, cena)
    await _ligar_envio(db, cena.geral)
    r = await _anexar(client, conversa_id, [("a.pdf", _pdf(), PDF)], legenda=None)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] == "texto_invalido"
    assert await _jobs(db) == []


async def test_mac_apenas_leitura_recusa_antes_do_arquivo(db, cena, client, admin):
    _, conversa_id = await _conversa_do_email(db, cena)
    await _ligar_envio(db, cena.geral)
    caixa = await db.get(MailMailbox, cena.geral.id)
    caixa.agent_can_send = False
    caixa.last_seen_at = datetime.now(UTC) - timedelta(minutes=10)
    await db.commit()
    r = await _anexar(client, conversa_id, [("a.pdf", _pdf(), PDF)])
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "mac_desconectado"
    assert await _jobs(db) == []


async def test_total_acima_do_teto_do_email_nao_sai(db, cena, client, admin, monkeypatch):
    _, conversa_id = await _conversa_do_email(db, cena)
    await _ligar_envio(db, cena.geral)
    monkeypatch.setattr(foto, "MAX_BYTES_EMAIL_PONTE", 100)
    r = await _anexar(client, conversa_id, [("a.pdf", _pdf(), PDF)])
    # Trava do envio (`EnvioRecusado`) → 409, como a da foto nos chats.
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "foto_invalida"
    assert await _jobs(db) == []


async def test_mesmo_pdf_logo_depois_e_repetido(db, cena, client, admin):
    _, conversa_id = await _conversa_do_email(db, cena)
    await _ligar_envio(db, cena.geral)
    pdf = _pdf()
    r = await _anexar(client, conversa_id, [("a.pdf", pdf, PDF)])
    assert r.status_code == 200, r.text
    # O Mac mandou (a resposta saiu): o mesmo arquivo de novo em seguida é repetido.
    agente = f"{MAIL}/agent/{cena.geral.id}"
    cab = {"Authorization": f"Bearer {TOKEN_GERAL}"}
    [tarefa] = (await client.post(f"{agente}/outbox/lease", json={}, headers=cab)).json()["jobs"]
    await client.post(
        f"{agente}/outbox/{tarefa['id']}/receipt",
        json={"lease_token": tarefa["lease_token"], "status": "sent", "message_id": "<y@tuta.com>"},
        headers=cab,
    )
    await rodar(db)
    r = await _anexar(client, conversa_id, [("b.pdf", pdf, PDF)], legenda="De novo.")
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "envio_repetido"


@pytest.mark.parametrize(
    ("nome", "esperado"),
    [
        ("Etiqueta de devolução.pdf", "Etiqueta_de_devolucao.pdf"),
        ("C:\\Users\\x\\ETIQUETA.PDF", "ETIQUETA.pdf"),
        ("", "foto.pdf"),
    ],
)
def test_nome_do_arquivo_sem_acento(nome, esperado):
    assert foto._nome_limpo(nome, PDF) == esperado
