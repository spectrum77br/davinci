# ruff: noqa: F401, F811 — fixtures reais compartilhadas da Central.
"""Operação explícita de e-mail, limitada às caixas já autorizadas.

M-732 (10/12/2026): a caixa de e-mail é só de administrador. A concessão
`atendimento_email_operacao` não opera mais nada (o 403 de toda rota humana está em
test_mail_admin_only.py); saíram os testes do operador que não é admin. Fica o que ainda vale:
as concessões não autorizam, a Lixeira segue de quem mexe e a fila antiga de um operador não sai.

PostgreSQL local e HTTP em processo; o conector é simulado, sem transporte externo.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.models.mail import MailDraft, MailMailbox, MailMessage, MailOutbox
from app.models.mail_admin import MailLixeira
from app.models.mail_atendimento import MailMailboxSettings
from app.services.mail_atendimento import administracao
from tests.test_mail_central import ROOT, account, claim, enable, ingest
from tests.test_mail_composer import compose, file_data


def grants(*, edit=True, delete=True):
    return {"atendimento_email_operacao": {"view": True, "edit": edit, "delete": delete}}


@pytest.fixture(autouse=True)
def _sem_recorte_de_privado(monkeypatch):
    """Estes testes são dos DIREITOS de operação com e-mails genéricos (que o
    índice chamaria de privados). O recorte do e-mail privado/de segurança para
    quem não é admin nem dono (12/11/2026) tem os testes em test_mail_usuarios.py."""
    monkeypatch.setattr(
        administracao,
        "filtro_da_caixa",
        lambda user, message_id=MailMessage.id, *, incluir_lixeira=False: (
            administracao.filtro_mensagem(user, message_id, incluir_lixeira=incluir_lixeira)
        ),
    )


async def operator(db, account, make_user, *, owner=False, permissions=None, company=False):
    user = await make_user(permissions=grants() if permissions is None else permissions)
    mailbox = await db.get(MailMailbox, UUID(account["mailbox"]["id"]))
    if owner:
        mailbox.owner_user_id = user.id
    db.add(
        MailMailboxSettings(
            mailbox_id=mailbox.id,
            leitores=[] if owner else [str(user.id)],
            visibilidade="empresa" if company else "privada",
            envio_modo="real",
        )
    )
    await db.commit()
    return user


@pytest.mark.parametrize(
    "permissions",
    [
        {"atendimento_email": {"view": True, "edit": True, "delete": True}},
        {"atendimento_email_leitura": {"view": True, "edit": True, "delete": True}},
        {"atendimento_email_aba": {"view": True, "edit": True, "delete": True}},
        grants(edit=False, delete=False),
    ],
)
async def test_concessoes_de_leitura_e_antigas_nao_autorizam_operacao(
    client,
    account,
    db,
    make_user,
    auth_as,
    permissions,
):
    mid = await ingest(client, account)
    user = await operator(db, account, make_user, permissions=permissions)
    auth_as(user)
    box = account["mailbox"]["id"]
    for method, path, body in (
        ("get", f"{ROOT}/mailboxes/{box}/compose-context", None),
        ("get", f"{ROOT}/mailboxes/{box}/outbox", None),
        ("get", f"{ROOT}/mailboxes/{box}/drafts", None),
        ("post", f"{ROOT}/mailboxes/{box}/drafts", {"text": "Não autorizado"}),
        ("post", f"{ROOT}/mailboxes/{box}/send", compose()),
        ("post", f"{ROOT}/messages/{mid}/reply", {"request_id": str(uuid4()), "text": "Não"}),
        ("post", f"{ROOT}/messages/{mid}/trash", {}),
        ("post", f"{ROOT}/messages/{mid}/restore", {}),
        ("get", f"{ROOT}/mailboxes/{box}/trash", None),
    ):
        response = await getattr(client, method)(
            path, **({"json": body} if body is not None else {})
        )
        assert response.status_code == 403, (method, path, response.text)
        assert response.json()["detail"]["code"] == "admin_only"
    assert await db.scalar(select(func.count()).select_from(MailOutbox)) == 0
    assert await db.scalar(select(func.count()).select_from(MailDraft)) == 0


@pytest.mark.parametrize("owner", [False, True])
@pytest.mark.parametrize("kind", ["reply", "compose"])
async def test_envio_pendente_de_quem_nao_e_admin_nao_sai_m732(
    client,
    account,
    db,
    make_user,
    auth_as,
    owner,
    kind,
):
    """M-732 (10/12/2026): operar a caixa é só de administrador. Um envio que um operador deixou
    na fila antes da mudança não sai pelo Mac: o conector confere o autor com a mesma regra
    (`administracao.pode_responder_caixa`)."""
    mid = await ingest(client, account)
    await enable(client, account)
    user = await operator(db, account, make_user, owner=owner)
    auth_as(account["admin"])
    if kind == "reply":
        queued = await client.post(
            f"{ROOT}/messages/{mid}/reply",
            json={"request_id": str(uuid4()), "text": "Fila de antes da M-732"},
        )
    else:
        queued = await client.post(
            f"{ROOT}/mailboxes/{account['mailbox']['id']}/send", json=compose()
        )
    assert queued.status_code == 202, queued.text
    job = await db.get(MailOutbox, UUID(queued.json()["id"]))
    job.author_user_id = user.id
    await db.commit()
    assert await claim(client, account) == []
    await db.refresh(job)
    assert job.status == "failed" and job.error_code == "author_access_revoked"


async def test_lixeira_preserva_restricao_de_admin_que_nao_mexe(
    client,
    account,
    monkeypatch,
):
    mid = await ingest(client, account)
    monkeypatch.setattr(get_settings(), "atendimento_usuarios", "outro@example.com")
    box = account["mailbox"]["id"]
    for method, path in (
        ("get", f"{ROOT}/mailboxes/{box}/trash"),
        ("post", f"{ROOT}/messages/{mid}/trash"),
        ("post", f"{ROOT}/messages/{mid}/restore"),
    ):
        result = await getattr(client, method)(path, **({"json": {}} if method == "post" else {}))
        assert result.status_code == 403, (method, path, result.text)
