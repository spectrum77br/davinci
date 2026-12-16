"""M-719 (10/12/2026, Prévia 133): Cadastros › Marketing — a sub-aba "Redes sociais" virou "Marcas x
redes sociais". Nomes no Histórico.

Só o nome muda: o caminho (/cadastros/redes-sociais, /redes-sociais, /api/redes-sociais), a tela, a
permissão `redes_sociais` e o banco ficam. O nome é GRAVADO no evento e nada é reescrito: os dois
nomes de antes ("Cadastros › Redes Sociais", com S maiúsculo, de /redes-sociais e /api/redes-sociais
desde 15/09; e "Cadastros › Redes sociais", o da sub-aba desde a M-148/M-692) vão para
TELAS_RENOMEADAS e o filtro por tela acha os três. O cadastro novo da M-720 ("Redes sociais") não
pode usar nenhum desses dois nomes: o filtro misturaria as duas telas.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from app.config import get_settings
from app.historico import nomes
from app.models import HistoricoAcesso, HistoricoEvento, UserRole
from app.security.jwt import issue_session_token

HOJE = "Cadastros › Marketing › Marcas x redes sociais"
ANTES = ("Cadastros › Redes Sociais", "Cadastros › Redes sociais")


def test_m719_pagina_e_api_gravam_o_nome_novo():
    assert nomes.tela_da_pagina("/cadastros/redes-sociais") == HOJE
    # o endereço antigo, que leva à sub-aba (a volta da Shopee chega por ele; a query do Referer
    # não chega aqui: historico/middleware._pagina fica só com o caminho)
    assert nomes.tela_da_pagina("/redes-sociais") == HOJE
    # o plano B sem Referer: a API das contas (lista, senha, conectar, callback da Shopee)
    for caminho in (
        "/api/redes-sociais",
        "/api/redes-sociais/marca/123",
        "/api/redes-sociais/123/senha",
        "/api/redes-sociais/shopee/callback/abc",
    ):
        assert nomes.tela_da_api(caminho) == HOJE, caminho
    # Marcas, a vizinha do grupo, não mudou aqui (M-857, 13/12/2026: virou Marcas x sites)
    assert nomes.tela_da_pagina("/cadastros/marcas") == "Cadastros › Marketing › Marcas x sites"


def test_m719_os_dois_nomes_de_antes_aparecem_pelo_nome_novo():
    for antes in ANTES:
        assert nomes.TELAS_RENOMEADAS[antes] == HOJE
        assert nomes.tela_de_hoje(antes) == HOJE
        assert nomes.telas_do_filtro(antes) == [HOJE, *ANTES]
    assert nomes.tela_de_hoje(HOJE) == HOJE
    assert HOJE not in nomes.TELAS_RENOMEADAS
    assert nomes.telas_do_filtro(HOJE) == [HOJE, *ANTES]


def test_m719_nenhuma_pagina_nem_api_grava_o_nome_velho():
    for antes in ANTES:
        assert antes not in nomes.PAGINAS.values(), antes
        assert antes not in nomes.API.values(), antes


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def test_m719_filtro_acha_as_linhas_antigas_e_as_novas(client, db, make_user):
    """As linhas mostram o nome de hoje (M-966), seja qual for o gravado; o filtro por qualquer um
    dos três nomes acha as três; a lista de telas do filtro mostra só o nome de hoje."""
    eu = await make_user(role=UserRole.USER)
    db.add(HistoricoAcesso(user_id=eu.id, pode_gerenciar=False))
    agora = datetime.now(UTC)
    for tela, minutos in (
        ("Cadastros › Redes Sociais", 4),
        ("Cadastros › Redes sociais", 3),
        (HOJE, 2),
        ("Cadastros › Marcas", 1),
    ):
        db.add(
            HistoricoEvento(
                req_id=uuid.uuid4(),
                criado_em=agora - timedelta(minutes=minutos),
                ator_id=eu.id,
                ator_nome="Fulano",
                metodo="PATCH",
                rota="/api/x",
                caminho="/api/x",
                tela=tela,
                acao="alterou uma rede social",
                status=200,
                n_alteracoes=0,
            )
        )
    await db.commit()
    _logar(client, eu)

    r = await client.get("/api/historico")
    assert r.status_code == 200, r.text
    telas = r.json()["telas"]
    assert HOJE in telas
    assert not set(ANTES) & set(telas), "os nomes de antes não aparecem na lista do filtro"
    for filtro in (HOJE, *ANTES):
        r = await client.get("/api/historico", params={"tela": filtro})
        assert r.status_code == 200, r.text
        assert [e["tela"] for e in r.json()["items"]] == [HOJE] * 3, filtro
    r = await client.get("/api/historico", params={"tela": "Cadastros › Marcas"})
    assert [e["tela"] for e in r.json()["items"]] == ["Cadastros › Marketing › Marcas x sites"]
