"""Quem RESPONDE e-mail pela aba E-mail sem ser dono nem admin (28/10/2026).

Eduardo: "passe para o usuario marrocos acesso para ele conseguir responder os
emails de dentro do davinci, hoje so adm pode". A regra:

  • a permissão `atendimento_email` com ver E editar (`acesso.responde_email`)
    deixa RESPONDER o e-mail recebido nas caixas que a pessoa vê (leitor da
    caixa) — também na caixa da empresa, que antes exigia quem mexe;
  • só ver (editar desmarcado) continua só lendo: 404 como antes;
  • quem não vê a caixa não responde (404), mesmo com a permissão;
  • o Mac confere de novo na hora de enviar: tirou a permissão, a resposta
    na fila falha com `author_access_revoked`;
  • "Saiu/Não saiu" só da PRÓPRIA resposta; configurar a caixa continua do
    dono/admin.

29/10/2026 ("libere para o usuario marrocos poder enviar a mensagem"): quem
responde e vê a caixa INTEIRA também escreve e-mail novo (Nova mensagem,
rascunhos, encaminhar, anexos — `mail_composer.can_compose`); concessão
filtrada por loja continua sem o compositor.

30/10/2026, com as lojas do atendimento separadas por pessoa: "o email ninguém
pode ver a não ser admin né, já no atendimento eles vão ver só das caixas
dele". A aba E-mail volta a ser só de admin e `acesso.responde_email` não
concede mais nada: com ver+editar, quem não é dono/admin NÃO responde nem
escreve e-mail novo (os testes de antes, do marrocos respondendo, saíram).

M-732 (10/12/2026): a caixa de e-mail é só de administrador, e por inteiro — quem não é admin
nem lista as caixas: toda rota recusa com 403 (`admin_only`), com ou sem a permissão, leitor
da caixa ou não, e nada entra na fila.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import UserRole
from app.models.mail import MailOutbox
from tests.test_mail_central import ROOT, account, claim, enable, ingest  # noqa: F401
from tests.test_mail_composer import compose, send
from tests.test_mail_leitores import _por_leitores

RESPONDE = {"atendimento_email": {"view": True, "edit": True, "delete": False}}
SO_VE = {"atendimento_email": {"view": True, "edit": False, "delete": False}}


async def _cena(client, account, make_user, *, permissoes, leitor=True):  # noqa: F811
    message_id = await ingest(client, account)
    await enable(client, account)
    pessoa = await make_user(role=UserRole.USER, permissions=permissoes)
    if leitor:
        r = await _por_leitores(client, account["mailbox"]["id"], [pessoa.id])
        assert r.status_code == 200, r.text
    return message_id, pessoa


async def _responde(client, message_id, texto="Resposta do marrocos"):
    return await client.post(
        f"{ROOT}/messages/{message_id}/reply",
        json={"request_id": str(uuid4()), "text": texto},
    )


@pytest.mark.parametrize(
    ("permissoes", "leitor"),
    [(SO_VE, True), (RESPONDE, True), (RESPONDE, False)],
)
async def test_quem_nao_e_admin_nao_le_responde_nem_escreve_m732(
    client,
    account,  # noqa: F811
    make_user,
    auth_as,
    db,
    permissoes,
    leitor,
):
    message_id, pessoa = await _cena(
        client, account, make_user, permissoes=permissoes, leitor=leitor
    )
    box = account["mailbox"]["id"]
    auth_as(pessoa)
    for path in (f"{ROOT}/mailboxes", f"{ROOT}/mailboxes/{box}/compose-context"):
        r = await client.get(path)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "admin_only", (path, r.text)
    assert (await _responde(client, message_id)).status_code == 403
    assert (await send(client, account, compose())).status_code == 403
    assert (await client.post(f"{ROOT}/mailboxes/{box}/drafts", json={})).status_code == 403
    assert await db.scalar(select(MailOutbox.id)) is None
