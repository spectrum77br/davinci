"""Prévia 176, Parte C (M-994, 17/12/2026, dono: "Caixinha própria").

Cadastros › Atendimento › Contas ganhou a caixinha `cadastro_atendimento` (só o Ver vale), que nasce
desmarcada em todos os grupos (sem migração). Ela só fecha a ABA no web; o servidor não muda: o
GET /api/atendimento/canais continua do Atendimento (a Caixa usa as caixas), e o PATCH segue só do
administrador que mexe (a trava `_so_admin`).
"""

import pytest

from app.schemas.permissions import RESOURCES
from app.services.acesso_grupos import TELAS

pytestmark = pytest.mark.asyncio

CAIXA = {"atendimento_caixa": {"view": True}}


async def test_a_caixinha_entra_no_cadastro_de_grupos():
    assert "cadastro_atendimento" in RESOURCES
    assert "cadastro_atendimento" in TELAS


async def test_quem_ve_a_caixa_sem_a_caixinha_continua_lendo_as_caixas(client, make_user, auth_as):
    pessoa = await make_user(permissions=CAIXA)
    assert not (pessoa.permissions or {}).get("cadastro_atendimento", {}).get("view")
    auth_as(pessoa)
    r = await client.get("/api/atendimento/canais")
    assert r.status_code == 200, r.text
    assert isinstance(r.json(), list)
    # Configurar a caixa segue só do administrador que mexe (nada muda com a caixinha).
    com_caixinha = await make_user(
        email="cx@davinci-test.com", permissions={**CAIXA, "cadastro_atendimento": {"view": True}}
    )
    auth_as(com_caixinha)
    r = await client.patch(
        "/api/atendimento/canais/00000000-0000-0000-0000-000000000000", json={"modo": "observar"}
    )
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "atendimento_so_leitura"


async def test_sem_a_caixa_continua_sem_ler(client, make_user, auth_as):
    """A caixinha nova não abre o Atendimento: só com ela, as caixas seguem fechadas."""
    auth_as(await make_user(permissions={"cadastro_atendimento": {"view": True}}))
    r = await client.get("/api/atendimento/canais")
    assert r.status_code == 403, r.text
