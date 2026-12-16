"""M-761/762/763 (Prévia 144, 11/12/2026) — o Atendimento segue o cadastro de Plataforma (M-756).

Cobre o lado do servidor:
- `nome_no_texto`: o Nome do cadastro pelo código (com o apelido "mercadolivre"); sem leitura,
  as 11 de reserva; instagram/facebook/whatsapp/site fixos; fora do cadastro, o texto de hoje
  (ou o código; ou nada, no selo);
- os textos que usam: a reclamação ("aberta no …"), a etiqueta, o Banco de respostas (Obsidian), as
  Tarefas e o selo do E-mail ("JLAS2 · ML"; Carrefour e Netshoes ganham sigla);
- o filtro `?plataforma=` da lista aceita qualquer código do cadastro, lido na hora; o que não está
  em lugar nenhum continua 422.
"""

from __future__ import annotations

import pytest

from app.models import Plataforma
from app.routers import mail_caixa
from app.services import claude_tarefas
from app.services import plataformas as cadastro
from app.services.atendimento import banco_obsidian, etiqueta_fatos, reclamacoes
from app.services.atendimento.nome_plataforma import nome_no_texto

URL = "/api/atendimento"
PODE_TUDO = {"atendimento": {"view": True, "edit": True}, "atendimento_caixa": {"view": True}}


@pytest.fixture(autouse=True)
def _sem_leitura_guardada(monkeypatch):
    # Cada teste começa sem "a última leitura" de outro (vale a reserva).
    monkeypatch.setattr(cadastro, "_ultima", None)


async def _cadastro(db, *linhas: tuple[str, str]) -> None:
    for ordem, (codigo, nome) in enumerate(linhas, 1):
        db.add(Plataforma(codigo=codigo, nome=nome, ordem=ordem))
    await db.flush()
    await cadastro.plataformas_do_cadastro(db)


def test_sem_leitura_vale_a_reserva_e_as_fixas_ficam():
    assert nome_no_texto("ml") == "ML"
    assert nome_no_texto("mercadolivre") == "ML"
    assert nome_no_texto("shein", {"shein": "outro"}) == "Shein"
    assert nome_no_texto("netshoes") == "Netshoes"
    # As fixas: o texto de hoje de cada lugar.
    assert nome_no_texto("instagram", {"instagram": "Instagram"}) == "Instagram"
    assert nome_no_texto("site", {"site": "site"}) == "site"
    assert nome_no_texto("whatsapp") == "whatsapp"
    # Fora do cadastro: o de hoje; sem ele, o código (ou nada, com cru=False).
    assert nome_no_texto("xyz", {"xyz": "Xyz de hoje"}) == "Xyz de hoje"
    assert nome_no_texto("xyz") == "xyz"
    assert nome_no_texto("xyz", cru=False) is None
    assert nome_no_texto(None) is None
    assert nome_no_texto("") == ""


@pytest.mark.asyncio
async def test_o_nome_segue_o_cadastro_e_fora_dele_fica_o_de_hoje(db):
    await _cadastro(db, ("ml", "Mercado Livre"), ("kwai", "Kwai"))
    assert nome_no_texto("ml") == "Mercado Livre"
    assert nome_no_texto("kwai") == "Kwai"
    # A Shopee saiu do cadastro: cada texto continua com o de hoje (nada some).
    assert nome_no_texto("shopee", {"shopee": "Shopee"}) == "Shopee"
    assert nome_no_texto("shopee") == "shopee"
    assert nome_no_texto("instagram", {"instagram": "Instagram"}) == "Instagram"
    # Os textos do servidor que usam.
    assert reclamacoes.nome_plataforma("ml") == "Mercado Livre"
    assert reclamacoes.nome_plataforma("kwai") == "Kwai"
    assert reclamacoes.nome_plataforma("shopee") == reclamacoes.NOME_PLATAFORMA["shopee"]
    assert banco_obsidian._plat("ml") == "Mercado Livre"
    assert banco_obsidian._plat(None) == ""
    assert etiqueta_fatos.nome_no_texto is nome_no_texto
    assert claude_tarefas.nome_no_texto is nome_no_texto


def test_selo_do_email_sigla_do_cadastro():
    # A sigla de hoje fica igual para quem tinha; Carrefour e Netshoes passam a ter.
    assert nome_no_texto("ml", mail_caixa.SIGLA, cru=False) == "ML"
    assert nome_no_texto("shopee", mail_caixa.SIGLA, cru=False) == "Shopee"
    assert nome_no_texto("carrefour", mail_caixa.SIGLA, cru=False) == "Carrefour"
    assert nome_no_texto("netshoes", mail_caixa.SIGLA, cru=False) == "Netshoes"
    # Fora do cadastro e da sigla de hoje: sem sigla, como antes.
    assert nome_no_texto("xyz", mail_caixa.SIGLA, cru=False) is None


@pytest.mark.asyncio
async def test_filtro_aceita_codigo_do_cadastro_lido_na_hora(client, db, make_user, auth_as):
    auth_as(await make_user(permissions=PODE_TUDO))

    async def _status(plataforma: str) -> int:
        r = await client.get(f"{URL}/conversas", params={"plataforma": plataforma})
        if r.status_code == 422:
            assert r.json()["detail"]["code"] == "plataforma_invalida"
        return r.status_code

    # Sem nada no cadastro vale a reserva: a Shein (que a caixa não lê) é aceita, a lista vem vazia.
    assert await _status("shein") == 200
    assert await _status("kwai") == 422
    assert await _status("ml,xyz") == 422
    # Incluída no cadastro: vale na hora, sem publicar código.
    db.add(Plataforma(codigo="kwai", nome="Kwai", ordem=1))
    await db.commit()  # a rota lê com a sessão dela
    r = await client.get(f"{URL}/conversas", params={"plataforma": "kwai"})
    assert r.status_code == 200, r.text
    assert r.json()["itens"] == []
    assert await _status("kwai,ml") == 200
    assert await _status("xyz") == 422
