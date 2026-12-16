"""Quem SÓ VIA a aba E-mail (04/11/2026): desde a M-732/M-733, nada.

De 04/11 a 10/12/2026, quem não era admin e tinha `atendimento_email_aba` view lia a aba nas lojas
dele. M-732/M-733 (Harry 10/12/2026, Prévia 139): a caixa de e-mail só de administrador, na API
também.

"A caixa de e-mail só pode ser acessada por usuário do tipo administrador" — administrador é o
perfil Administrador no cadastro de usuários. O que não pode falhar:

  • as regras de `services/atendimento/acesso.py`: só administrador ativo vê, lê e opera a caixa;
    as concessões `atendimento_email_aba`, `_leitura` e `_operacao` não abrem mais nada;
  • as rotas que só a aba E-mail usa recusam quem não é administrador (403), com qualquer uma
    dessas concessões;
  • a Caixa do Atendimento não muda: a contagem da barra de lojas (`?por_loja=true`) responde para
    quem vê o Atendimento.
(/api/mail/*: tests/test_mail_admin_only.py, com as mesmas concessões.)
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.models import UserRole, UserStatus
from app.services.atendimento import acesso
from tests.test_atendimento_separa_email import URL

# M-959 (16/12/2026): a Caixa do Atendimento pelo grupo.
CAIXA = {"atendimento_caixa": {"view": True}}

EMAIL = f"{URL}/email"
TUDO = {"view": True, "edit": True, "delete": True}
CONCESSOES = {
    "aba": {"atendimento_email_aba": TUDO},
    "leitura": {"atendimento_email_leitura": TUDO},
    "operacao": {"atendimento_email_operacao": TUDO},
    "todas": {
        "atendimento_email_aba": TUDO,
        "atendimento_email_leitura": TUDO,
        "atendimento_email_operacao": TUDO,
        "atendimento_email": TUDO,
    },
}
REGRAS = (
    acesso.ve_caixa_email,
    acesso.ve_aba_email,
    acesso.opera_caixa_email,
    acesso.so_le_filas_email,
    acesso.le_filas_email,
    acesso.responde_email,
)


def _pessoa(role: UserRole, status: UserStatus = UserStatus.ACTIVE, permissions=None):
    return SimpleNamespace(
        role=role,
        status=status,
        permissions=permissions or {},
        email="x@exemplo.invalid",
        stock_tags=[],
    )


@pytest.mark.parametrize("nome", list(CONCESSOES))
def test_regras_so_de_administrador(nome):
    comum = _pessoa(UserRole.USER, permissions=CONCESSOES[nome])
    for regra in REGRAS:
        assert regra(comum) is False, (nome, regra.__name__)
    assert acesso.opera_caixa_email(comum, excluir=True) is False
    admin = _pessoa(UserRole.ADMIN)
    assert acesso.ve_caixa_email(admin) and acesso.ve_aba_email(admin)
    assert acesso.opera_caixa_email(admin) and acesso.opera_caixa_email(admin, excluir=True)
    assert acesso.so_le_filas_email(admin) is False
    assert acesso.responde_email(admin) is False  # o admin responde como admin
    # Operar exige o administrador ativo (como antes); o login já barra o suspenso.
    assert acesso.opera_caixa_email(_pessoa(UserRole.ADMIN, status=UserStatus.SUSPENDED)) is False


ROTAS_DA_ABA = [
    ("get", f"{EMAIL}/filas", None),
    ("get", f"{EMAIL}/emails", None),
    ("get", f"{EMAIL}/envios", None),
    ("get", f"{EMAIL}/pastas", None),
    ("get", f"{EMAIL}/regras", None),
    ("get", f"{EMAIL}/informativos", None),
    ("get", f"{EMAIL}/saude", None),
    ("post", f"{EMAIL}/lixeira-lote", {"tipo": "emails", "itens": [{"id": str(uuid4())}]}),
    ("post", f"{EMAIL}/lixeira-selecao", {}),
]


@pytest.mark.parametrize("nome", list(CONCESSOES))
async def test_rotas_da_aba_recusam_quem_nao_e_admin(client, make_user, auth_as, nome):
    pessoa = await make_user(permissions={**CAIXA, **CONCESSOES[nome]})
    auth_as(pessoa)
    for metodo, rota, corpo in ROTAS_DA_ABA:
        opcoes = {"json": corpo} if corpo is not None else {}
        r = await getattr(client, metodo)(rota, **opcoes)
        assert r.status_code == 403, (nome, metodo, rota, r.text)
    # A Caixa não muda: a barra de lojas continua lendo a contagem por loja.
    r = await client.get(f"{EMAIL}/contagens", params={"por_loja": "true"})
    assert r.status_code == 200, (nome, r.text)
